"""Ejecucion de Java y Python en un contenedor Docker efimero, sin privilegios (ADR-060).

Motor de ejecucion del servicio. Reemplaza a Judge0, que quedo superado por el
ADR-060 tras medir el spike.

## Por que se cambio

Judge0 resulto tener dos costos que el ADR no anticipo del todo:

  - `isolate` exige **cgroups v1**. Las distros modernas traen v2, asi que no
    levanta ni en la maquina de desarrollo ni en un VPS reciente sin tocar GRUB.
  - Exige **contenedor privilegiado**, que es lo que obliga a sacarlo del VPS de
    produccion (D2 del ADR) y por lo tanto a pagar cloud o un servidor aparte.

Un `docker run` plano no tiene ninguno de los dos problemas: anda con cgroups
v2 y **no necesita privilegios**. El aislamiento pasa a ser el de Docker — el
mismo que la plataforma ya usa para sus 12 servicios — en vez de una superficie
nueva.

## Lo que este modulo NO resuelve

**Quien puede invocar `docker run`.** Si el execution-service monta
`/var/run/docker.sock`, eso equivale a root en el host y seria peor que el
problema original. Las salidas son un socket-proxy que solo permita `run` sobre
una imagen fija, o correr esta pieza fuera de contenedor. Es el gate del ADR-060:
hasta que este resuelto, la ejecucion NO se habilita en produccion.

## Controles aplicados

Todos desde el arranque, no agregados despues:

  --network=none              sin salida de red (control C2 del ADR-059)
  --read-only + tmpfs         sin escritura al filesystem salvo /tmp acotado
  --cap-drop=ALL              sin capabilities
  --security-opt no-new-privileges   no puede escalar via setuid
  --user                      no corre como root dentro del contenedor
  --memory / --cpus / --pids-limit   limites por corrida, explicitos
  --memory-swap / --ulimit    sin swap; tope de archivos abiertos y de tamaño
  --pull=never                una corrida no descarga imagenes
  tmpfs noexec                /work guarda fuente y .class, no ejecutables
  -e SRC (sin valor)          el fuente no queda en la linea de comandos
  timeout externo             `docker run` tambien se puede colgar
  --name + docker kill        al vencer el wall-time se mata el CONTENEDOR,
                              no solo el CLI (HU-015, C08)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from execution_service.config import settings
from execution_service.services.sandbox_types import SandboxResult, SandboxStatus

logger = logging.getLogger(__name__)

# La imagen sale de config: en produccion se pinea por digest (control C1).

# Usuario sin privilegios dentro del contenedor. 65534 = nobody.
CONTAINER_USER = "65534:65534"

# ── Techo de corridas simultaneas ────────────────────────────────────────────
#
# Sin esto, N alumnos apretando "Ejecutar" a la vez lanzan N contenedores a la
# vez. Compilar Java es CPU-bound, asi que se pelean por los cores del host y
# cada corrida tarda mas — hasta pasarse del wall-time y morir por timeout.
#
# Medido sobre 4 CPUs (el hardware del VPS), con la imagen ya bajada:
#
#     30 concurrentes -> 8,3 s, 30/30 ok   (83% del presupuesto de 10 s)
#     40 concurrentes -> 28 de 40 MUEREN por timeout
#     60 concurrentes -> mueren las 60
#
# No degrada suave: se cae de golpe entre 30 y 40.
#
# Y el modo de falla es peor que "lento". Un timeout por contencion del host es
# INDISTINGUIBLE de un bucle infinito del alumno: los dos devuelven
# `timed_out=True` -> `CaseStatus.ERROR` -> cuenta como fallo -> N3. O sea que
# bajo carga, alumnos que escribieron codigo correcto quedan registrados en el
# corpus como que fallaron, por culpa del servidor. Es el mismo problema que
# `ctr_emitter` evita para el fallo de infraestructura, deflactando en vez de
# inflar — y tampoco se nota, porque el evento se ve igual que uno legitimo.
#
# Con el techo puesto, el excedente ESPERA en vez de morir. Esperar unos
# segundos es honesto; fallar y quedar mal anotado en el corpus, no. El endpoint
# ya es asincrono con consulta de estado (D2), asi que la espera no congela nada
# del lado del alumno.
#
# El techo vive ACA y no en el execution-service a proposito: este modulo corre
# dentro del runner, que es el unico componente con acceso al socket de Docker
# (ADR-060 D3). Es el unico punto por el que pasan todas las corridas — un
# limite en el servicio no se sostendria con mas de una replica.
#
# ⚠️ El semaforo es POR PROCESO. Hoy se sostiene porque el runner corre con un
# solo worker (`Dockerfile.runner` no pasa `--workers`, y uvicorn default es 1).
# El dia que alguien agregue `--workers N`, el techo real pasa a ser 8*N sin que
# nadie toque el 8 — y el sandbox vuelve al precipicio medido. Si hace falta
# escalar el runner, el techo tiene que salir del proceso (Redis) o el numero
# tiene que dividirse por la cantidad de workers. `verificar_configuracion_segura`
# no lo puede detectar: el proceso no sabe cuantos hermanos tiene.
_semaforo: asyncio.Semaphore | None = None


def _obtener_semaforo() -> asyncio.Semaphore:
    """Semaforo perezoso: se crea en el loop que corre, no al importar."""
    global _semaforo
    if _semaforo is None:
        _semaforo = asyncio.Semaphore(settings.execution_max_concurrent_runs)
    return _semaforo


@dataclass(frozen=True)
class DockerRunResult:
    """Resultado crudo de una corrida. Se mapea al formato del sistema aparte."""

    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    compile_failed: bool
    # La corrida se corto porque el programa paso el tope de salida. Va con
    # `exit_code=-1`: se trata como error del programa, no como infraestructura.
    salida_excedida: bool = False


# Tamano de cada lectura del pipe. La memoria por corrida queda acotada por el
# tope de salida mas un bloque, no por lo que el programa llegue a imprimir.
_BLOQUE_LECTURA = 64 * 1024


def _acotar(crudo: bytes, *, parcial: bool = False) -> str:
    """Corta la salida en `execution_max_output_bytes` y lo AVISA.

    POR QUE EXISTE (reporte de una alumna de Prog 2, 2026-09-01)
    -----------------------------------------------------------
    Nada acotaba la salida. `proc.communicate()` acumula todo lo que el programa
    escriba, y el modo de falla mas comun de quien recien arranca —un bucle que
    imprime— produce cientos de MB en los 10 segundos de wall-time. Esa cadena
    despues viaja entera: a Redis con TTL de 600s, de ahi al navegador, y el
    navegador la mete en el DOM.

    O sea que un `while(true)` de un alumno podia:
      - inflar Redis en el mismo VPS que ya corre al 82,8% en reposo;
      - y colgarle la pestaña al alumno al renderizarla.

    Lo segundo importa para el sintoma reportado: la pestaña colgada se ve
    exactamente como "la plataforma se quedo en un bucle infinito", aunque el
    bucle sea del programa y ya lo hayamos matado.

    La marca NO es decorativa. Una salida cortada en silencio se lee como
    completa, y el alumno buscaria el error en la logica de su programa en vez
    de en la cantidad que imprime.

    La lectura del pipe tambien tiene tope (`_leer_acotado`): el pico de memoria
    por corrida es el tope mas un bloque, y al pasarlo se mata el contenedor.
    """
    limite = settings.execution_max_output_bytes
    if len(crudo) <= limite:
        return crudo.decode("utf-8", errors="replace")
    # Se corta sobre los BYTES y se decodifica con `replace`: partir a la mitad
    # un caracter multibyte es normal aca, y `replace` lo vuelve un simbolo en
    # vez de una excepcion.
    texto = crudo[:limite].decode("utf-8", errors="replace")
    # `parcial`: se dejo de leer al pasar el tope, el total ya no se conoce.
    kb = f"mas de {limite // 1024}" if parcial else str(len(crudo) // 1024)
    return (
        f"{texto}\n\n"
        f"[... salida cortada: tu programa imprimio {kb} KB y solo se muestran "
        f"los primeros {limite // 1024} KB. Si no esperabas tanta salida, "
        f"probablemente tengas un bucle que imprime y nunca termina.]"
    )


def _limite_interno() -> str:
    """Prefijo que limita el tiempo del programa DENTRO del contenedor.

    Vence un poco despues del wall-time de afuera (que es el que marca
    `timed_out`): sirve para que el contenedor termine solo aunque el runner
    haya dejado de existir.
    """
    return f"timeout -s KILL {int(settings.execution_wall_time_limit_seconds) + 2}"


def _docker_args() -> list[str]:
    """`docker run` de Java. El comando no cambio con HU-015."""
    return _docker_args_base(
        imagen=settings.java_image,
        # Se compila y ejecuta en /work (tmpfs). El exit code 101 se reserva
        # para "no compilo", que es distinto de "el programa fallo".
        comando=(
            'printf %s "$SRC" > Main.java && javac Main.java 2>&1 || exit 101; '
            f"{_limite_interno()} java Main"
        ),
    )


# Preludio de Python (HU-015). PARIDAD con el shim de Pyodide
# (`web-teacher/src/lib/pyodideRunner.ts::_fake_input` y el de
# `web-student/CodeEditor.tsx`): el prompt de `input(prompt)` NO entra a la
# salida que se compara contra la esperada (change
# `comparacion-ignora-el-prompt-del-input`). CPython lo escribiria a stdout, y
# entonces un `input("Ingrese n: ")` correcto fallaria TODOS los casos en el
# servidor y pasaria en el navegador — que es exactamente el "la IA lee que
# fallo todo" que HU-015 vino a cerrar. Fin de stdin = `EOFError`, igual que
# el shim.
#
# `SystemExit` es error (HU-015, C10). Los dos shims de Pyodide
# (`web-student/src/components/CodeEditor.tsx` y
# `web-teacher/src/lib/pyodideRunner.ts`) atrapan `BaseException`, asi que un
# `exit()`, `quit()` o `sys.exit(0)` es un error en el Probar del alumno. En
# CPython `sys.exit(0)` termina con codigo 0 y el servidor lo aprobaba: el mismo
# codigo pasaba en la correccion y fallaba en el navegador. Aca se convierte en
# salida distinta de 0 con el motivo en stderr. Un codigo entero distinto de 0
# se conserva (`sys.exit(101)` sigue saliendo con 101, que en Python NO es
# "no compila", N05); `None`, 0 o un texto salen con 1.
_PRELUDIO_PYTHON = (
    "import builtins, runpy, sys\n"
    "_leer = builtins.input\n"
    "def _input(prompt=''):\n"
    "    return _leer()\n"
    "builtins.input = _input\n"
    "try:\n"
    "    runpy.run_path('main.py', run_name='__main__')\n"
    "except SystemExit as _e:\n"
    "    _c = _e.code\n"
    "    sys.stderr.write('SystemExit: el programa termino con exit(), quit() o '\n"
    "                     'sys.exit(%r). En la plataforma eso cuenta como error, '\n"
    "                     'igual que en el navegador.\\n' % (_c,))\n"
    "    sys.exit(_c if isinstance(_c, int) and not isinstance(_c, bool) and _c != 0 else 1)\n"
)


def _docker_args_python() -> list[str]:
    """`docker run` de Python: mismas banderas que Java, otra imagen y comando.

    No hay paso de compilacion: un `SyntaxError` es un error de ejecucion
    (`exit_code` != 0), y el 101 no significa nada especial (ver `run_python`).
    """
    return _docker_args_base(
        imagen=settings.python_image,
        comando=f'printf %s "$SRC" > main.py && {_limite_interno()} python3 -c "$PRELUDIO"',
        env_extra={"PRELUDIO": _PRELUDIO_PYTHON},
    )


def _docker_args_pseint() -> list[str]:
    """`docker run` de PSeInt (HU-030): mismas banderas, otra imagen y comando.

    La imagen trae el mismo interprete que corre en el navegador
    (`packages/pseint`), con el punto de entrada en `/opt/pseint/run.js`: lee
    el fuente de `SRC` y la entrada de stdin, y sale con 101 si hay un error de
    sintaxis ("no compila", como Java), 1 si hay un error de ejecucion o se
    paso del limite de pasos, y 0 si termino bien.
    """
    return _docker_args_base(
        imagen=settings.pseint_image,
        comando=f"{_limite_interno()} node /opt/pseint/run.js",
    )


# Limites por contenedor que no dependen de la configuracion.
_MAX_ARCHIVOS_ABIERTOS = 512
_MAX_BYTES_POR_ARCHIVO = 64 * 1024 * 1024


def _docker_args_base(
    *,
    imagen: str,
    comando: str,
    env_extra: dict[str, str] | None = None,
) -> list[str]:
    """Banderas de aislamiento COMPARTIDAS por todos los lenguajes.

    Imagen y comando los fija el codigo de este modulo, nunca el caller: el
    runner solo recibe `{source_code, stdin, language}` (ADR-060 D3).
    """
    env = [a for k, v in (env_extra or {}).items() for a in ("-e", f"{k}={v}")]
    return [
        "docker",
        "run",
        "--rm",
        # Sin `-i` el contenedor NO recibe stdin: lo que `communicate()` escribe
        # en el pipe del CLI se pierde, y el programa del alumno arranca con la
        # entrada vacia. El sintoma es un NoSuchElementException de Scanner que
        # se lee como error del alumno y no del sandbox, justo en los ejercicios
        # que leen entrada — o sea la mayoria de los del PID.
        #
        # NO va `-t`: un TTY mezcla stdout con stderr y nos rompe la comparacion
        # contra la salida esperada.
        "-i",
        # C2 del ADR-059: el codigo del alumno NO tiene salida de red.
        "--network=none",
        # Marca de los contenedores de ejecucion: el barrido filtra por esto.
        "--label=sandbox=exec",
        # El daemon de Docker escribe TODO el stdout del contenedor a
        # `/var/lib/docker/containers/<id>/<id>-json.log`, sin techo y en disco.
        # `_acotar` no lo toca: corta lo que sale de ESTE proceso, no lo que el
        # daemon persiste por su cuenta.
        #
        # No es hipotetico. El 2026-09-01, sobre la maquina de desarrollo del
        # equipo, ese directorio tenia 336 GB en `*-json.log` —dos archivos
        # sueltos de 18 GB— y habia llenado un disco de 460 GB. Peor: el
        # `docker system df` reportaba 26 GB, porque NO cuenta los logs de
        # contenedores. La herramienta que deberia avisar tiene el punto ciego
        # justo donde esta el problema.
        #
        # Aca no perdemos nada: la salida del alumno viaja por el pipe, que es
        # de donde la leemos. El log del daemon es una copia que nadie consulta.
        "--log-driver=none",
        # La imagen ya esta en el host (el runner la baja al arrancar, fijada
        # por digest). Una corrida nunca dispara una descarga: si falta, falla.
        "--pull=never",
        f"--memory={settings.execution_memory_limit_kb}k",
        # Igual a `--memory`: sin swap. Sin esto el contenedor puede usar otro
        # tanto de swap del host y el limite de memoria vale el doble.
        f"--memory-swap={settings.execution_memory_limit_kb}k",
        # CPUs por contenedor, explicito. NO derivado del limite de tiempo: eso
        # acoplaba dos cosas independientes y hacia que subir el timeout
        # multiplicara el consumo de CPU en silencio, tirando abajo el techo de
        # concurrencia. Ver el comentario en `config.execution_cpu_shares`.
        f"--cpus={settings.execution_cpu_shares:.2f}",
        f"--pids-limit={settings.execution_max_processes}",
        # Descriptores abiertos y tamaño maximo de un archivo escrito. El tmpfs
        # ya acota el total; esto acota cada archivo y la cantidad de abiertos.
        f"--ulimit=nofile={_MAX_ARCHIVOS_ABIERTOS}:{_MAX_ARCHIVOS_ABIERTOS}",
        f"--ulimit=fsize={_MAX_BYTES_POR_ARCHIVO}:{_MAX_BYTES_POR_ARCHIVO}",
        "--read-only",
        # Escribible pero acotado: javac necesita escribir los .class. `mode=1777`
        # es lo que hace falta para que el usuario sin privilegios pueda escribir
        # — el tmpfs se monta como root y sin esto `cp` da "Permission denied".
        #
        # `noexec`: ahi se escriben el fuente y los `.class`, que el interprete
        # LEE; ninguno de los tres lenguajes ejecuta un binario desde /work.
        # `nosuid` y `nodev` por la misma razon: no hacen falta.
        "--tmpfs=/work:rw,size=64m,noexec,nosuid,nodev,mode=1777",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--user={CONTAINER_USER}",
        # El fuente viaja por ENV, NO por bind mount. Un `-v /tmp/exec-xxx:/src`
        # lo resuelve el DAEMON, y el daemon vive en el host: con el runner
        # adentro de un contenedor esa ruta no existe del otro lado, Docker monta
        # un directorio vacio SIN error, y el `cp` falla con "No such file or
        # directory". En local no se ve, porque ahi el runner no esta
        # containerizado y la ruta si es del host — o sea que la unica topologia
        # que rompe es exactamente la de produccion.
        #
        # Detectado el 2026-08-05 corriendo el spike sobre el despliegue real:
        # 0/30 corridas exitosas, y aun asi el resto del script reportaba OK
        # (el bucle infinito "se cortaba" en 0,32s y la red figuraba bloqueada,
        # porque nunca se ejecuto codigo). Un control sobre algo que no corrio
        # siempre pasa.
        #
        # Por ENV anda igual containerizado o no, que es lo que cierra la
        # asimetria dev/prod de raiz.
        #
        # `-e SRC` SIN valor: el CLI de Docker toma el valor de su propio
        # entorno, que le pone `_correr`. Con `-e SRC=<codigo>` el codigo del
        # alumno quedaba en la linea de comandos del `docker run`, visible en la
        # lista de procesos del runner mientras durara la corrida.
        "-e",
        "SRC",
        *env,
        "-w",
        "/work",
        imagen,
        "sh",
        "-c",
        comando,
    ]


async def run_java(source_code: str, stdin: str = "") -> DockerRunResult:
    """Compila y ejecuta un archivo Java unico en un contenedor aislado.

    Espera turno si ya hay `execution_max_concurrent_runs` corridas en vuelo.
    La espera NO consume el wall-time del alumno: el cronometro arranca recien
    cuando se lanza el contenedor. Es la diferencia entre encolar y fallar.
    """
    semaforo = _obtener_semaforo()
    if semaforo.locked():
        logger.info(
            "sandbox_saturado techo=%s — la corrida espera turno",
            settings.execution_max_concurrent_runs,
        )
    async with semaforo:
        return await _run_java_sin_techo(source_code, stdin)


async def run_python(source_code: str, stdin: str = "") -> DockerRunResult:
    """Ejecuta un archivo Python unico en un contenedor aislado (HU-015).

    Lo usa la correccion con IA para tener el resultado real de cada caso. El
    "Probar" del alumno NO pasa por aca: sigue en Pyodide (ADR-033).

    Mismo semaforo y mismo wall-time que Java: una corrida de Python le saca
    un cupo al techo igual que una de Java.
    """
    semaforo = _obtener_semaforo()
    if semaforo.locked():
        logger.info(
            "sandbox_saturado techo=%s — la corrida espera turno",
            settings.execution_max_concurrent_runs,
        )
    async with semaforo:
        return await _correr(_docker_args_python(), stdin, source_code=source_code, compila=False)


async def run_pseint(source_code: str, stdin: str = "") -> DockerRunResult:
    """Ejecuta un algoritmo PSeInt en un contenedor aislado (HU-030).

    Como Python, solo para la correccion con IA: el alumno ejecuta y prueba en
    el navegador. A diferencia de Python, hay "no compila": el interprete
    revisa la sintaxis antes de ejecutar y sale con 101 si hay un error.

    El que llama se asegura de que `settings.pseint_image` no este vacia (el
    runner responde `lenguaje_no_disponible` sin llegar aca).
    """
    semaforo = _obtener_semaforo()
    if semaforo.locked():
        logger.info(
            "sandbox_saturado techo=%s — la corrida espera turno",
            settings.execution_max_concurrent_runs,
        )
    async with semaforo:
        return await _correr(_docker_args_pseint(), stdin, source_code=source_code, compila=True)


async def _run_java_sin_techo(source_code: str, stdin: str = "") -> DockerRunResult:
    """El cuerpo real. Separado para que el wall-time NO cuente la espera."""
    return await _correr(_docker_args(), stdin, source_code=source_code, compila=True)


# Techo del `docker kill` de limpieza. Corto a proposito: si el daemon no
# responde en este tiempo, el alumno ya espero el wall-time entero y no tiene
# que esperar otro tanto por una limpieza.
_KILL_TIMEOUT_SECONDS = 5.0


def _nombre_de_corrida() -> str:
    """Nombre unico por corrida. `uuid4` evita choques entre corridas en paralelo."""
    return f"exec-{uuid4().hex}"


def _con_nombre(args: list[str], nombre: str) -> list[str]:
    """Inserta `--name` despues de `docker run`, sin tocar el resto del comando."""
    return [*args[:2], f"--name={nombre}", *args[2:]]


async def _matar_contenedor(nombre: str) -> None:
    """`docker kill <nombre>`, sin propagar nada.

    Si el contenedor ya termino (o nunca llego a crearse), `docker kill` falla
    y eso esta bien: lo unico que importa es que no quede vivo. Un error acá no
    puede convertir un timeout del alumno en un fallo de infraestructura.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "kill",
            nombre,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        logger.warning("docker_kill_no_se_pudo_lanzar nombre=%s", nombre)
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=_KILL_TIMEOUT_SECONDS)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        logger.warning("docker_kill_timeout nombre=%s", nombre)


async def _leer_acotado(
    stream: asyncio.StreamReader | None,
    on_exceso: Callable[[], Awaitable[None]],
) -> tuple[bytes, bool]:
    """Lee un pipe de a bloques y para al pasar `execution_max_output_bytes`.

    Devuelve lo leido y si se paso del tope. Al pasarlo llama a `on_exceso`
    (que mata la corrida) y deja de leer.
    """
    if stream is None:
        return b"", False
    limite = settings.execution_max_output_bytes
    partes: list[bytes] = []
    total = 0
    while True:
        bloque = await stream.read(_BLOQUE_LECTURA)
        if not bloque:
            return b"".join(partes), False
        partes.append(bloque)
        total += len(bloque)
        if total > limite:
            await on_exceso()
            return b"".join(partes), True


async def _escribir_stdin(proc: asyncio.subprocess.Process, datos: bytes) -> None:
    """Escribe la entrada y cierra. Si el programa ya cerro su stdin, no es error."""
    if proc.stdin is None:
        return
    try:
        proc.stdin.write(datos)
        await proc.stdin.drain()
    except OSError:  # BrokenPipeError y ConnectionResetError son OSError
        pass
    finally:
        with contextlib.suppress(OSError):
            proc.stdin.close()


async def _correr(
    args: list[str], stdin: str, *, source_code: str, compila: bool
) -> DockerRunResult:
    """Lanza el `docker run` y aplica el wall-time.

    El fuente viaja en el entorno del CLI (`SRC`), no en sus argumentos: el
    `-e SRC` de `_docker_args_base` lo reenvia al contenedor.

    `compila=True` (Java y PSeInt): el 101 es "no compila".
    `compila=False` (Python): el 101 no se lee como fallo de compilacion. Un
    `sys.exit(101)` del alumno es un error de ejecucion comun, y tratarlo como
    "no compila" le cortaria la correccion con un motivo falso.

    La salida se lee de a bloques con tope: si el programa imprime mas, se mata
    el contenedor y la corrida cuenta como error del programa (`exit_code=-1`,
    `salida_excedida=True`), no como fallo de infraestructura.
    """
    nombre = _nombre_de_corrida()
    proc = await asyncio.create_subprocess_exec(
        *_con_nombre(args, nombre),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "SRC": source_code},
    )

    async def _cortar() -> None:
        proc.kill()
        await _matar_contenedor(nombre)

    async def _todo() -> tuple[bytes, bool, bytes, bool]:
        escritura = asyncio.ensure_future(_escribir_stdin(proc, stdin.encode()))
        try:
            (out, ex_out), (err, ex_err) = await asyncio.gather(
                _leer_acotado(proc.stdout, _cortar),
                _leer_acotado(proc.stderr, _cortar),
            )
            await proc.wait()
        finally:
            escritura.cancel()
        return out, ex_out, err, ex_err

    try:
        out, ex_out, err, ex_err = await asyncio.wait_for(
            _todo(), timeout=settings.execution_wall_time_limit_seconds
        )
    except TimeoutError:
        # `docker run` tambien se puede colgar: el limite del contenedor no
        # cubre el caso de que el daemon no responda.
        proc.kill()
        await proc.wait()
        # Matar el CLI NO mata el contenedor (HU-015, C08). El `docker run` es
        # solo un cliente del daemon: muerto el CLI, el contenedor sigue al
        # 100% de CPU y `--rm` recien actua cuando termina, o sea nunca en un
        # `while True`. Se lo mata por nombre.
        await _matar_contenedor(nombre)
        return DockerRunResult(
            exit_code=-1, stdout="", stderr="", timed_out=True, compile_failed=False
        )

    if ex_out or ex_err:
        return DockerRunResult(
            exit_code=-1,
            stdout=_acotar(out, parcial=ex_out),
            stderr=_acotar(err, parcial=ex_err),
            timed_out=False,
            compile_failed=False,
            salida_excedida=True,
        )

    code = proc.returncode or 0
    return DockerRunResult(
        exit_code=code,
        stdout=_acotar(out),
        stderr=_acotar(err),
        timed_out=False,
        # 101 es el codigo que Java y PSeInt reservan para fallo de
        # compilacion (error de sintaxis). En Python no hay: siempre False.
        compile_failed=compila and code == 101,
    )


# ── Limpieza de contenedores de corridas anteriores ─────────────────────────


async def _docker(*args: str) -> tuple[int, str]:
    """Corre `docker <args>` con techo de tiempo. Nunca propaga: `(rc, stdout)`."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=_KILL_TIMEOUT_SECONDS)
    except (OSError, TimeoutError):
        return 127, ""
    return proc.returncode or 0, out.decode("utf-8", errors="replace").strip()


def _parsear_inicio(texto: str) -> datetime | None:
    """`2026-12-21T10:00:00.123456789Z` -> datetime (Docker da nanosegundos)."""
    base, _, resto = texto.strip().rstrip("Z").partition(".")
    fraccion = resto[:6].ljust(6, "0") if resto else "000000"
    try:
        return datetime.strptime(f"{base}.{fraccion}", "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=UTC)
    except ValueError:
        return None


async def barrer_huerfanos(edad_max_s: float, *, ahora: datetime | None = None) -> int:
    """Mata los contenedores de ejecucion con mas de `edad_max_s` segundos.

    Devuelve cuantos mato. Falla blanda: cualquier error del daemon da 0.
    """
    rc, ids = await _docker("ps", "-q", "--filter", "label=sandbox=exec")
    if rc != 0 or not ids:
        return 0
    ahora = ahora or datetime.now(UTC)
    matados = 0
    for cid in ids.split():
        rc, inicio = await _docker("inspect", "-f", "{{.State.StartedAt}}", cid)
        desde = _parsear_inicio(inicio) if rc == 0 else None
        if desde is None or (ahora - desde).total_seconds() <= edad_max_s:
            continue
        rc, _ = await _docker("kill", cid)
        if rc == 0:
            matados += 1
            logger.info("barrido_contenedor_viejo id=%s", cid)
    return matados


# ── Comparacion de salidas (JAVA-1) ──────────────────────────────────────────
#
# GEMELO OBLIGADO: `normalizarSalida` / `salidaCoincide` en
# `packages/contracts/src/comparacionSalida.ts`.
#
# Hay DOS implementaciones porque hay dos lenguajes, no dos runtimes: este
# modulo en Python, y el de TypeScript que importan LOS TRES frontends. Ese
# "tres" es la correccion del 2026-08-28: este comentario decia "DOS
# correctores" y habia un tercero sin declarar —el `normalize()` propio de
# `web-teacher/src/lib/pyodideRunner.ts`, el que pinta el verde cuando el
# docente prueba un ejercicio ANTES de asignarlo— que usaba el `\s` de JS y
# recortaba 24 code points en vez de 28. Un `expected_output` pegado con BOM
# le daba verde al docente y WRONG_ANSWER en silencio a toda la cohorte. Por
# eso la copia de TS ahora vive en `packages/contracts` y se importa: una
# implementacion por lenguaje, no una por pantalla.
#
# Si las normalizaciones se separan, el MISMO codigo aprueba en un lenguaje y
# falla en el otro, y los conteos `passed`/`failed` que viajan al CTR dejan de
# ser comparables entre cohortes. Cualquier cambio acá va tambien allá, y al
# reves. El fixture `tests/fixtures/paridad-salida.json` es el que lo ata: lo
# leen las suites de los dos lenguajes.

# Los blancos que se recortan al final de cada linea son los de `str.rstrip()`
# sin argumentos, o sea `str.isspace()`. ESTE LADO ES LA REFERENCIA: el gemelo
# de JavaScript enumera a mano ese mismo set (`CODIGOS_BLANCOS` en
# `packages/contracts/src/comparacionSalida.ts`) porque el `\s` de JS NO es `isspace()` de Python —
# `\s` incluye `﻿`, que Python no considera blanco, y le faltan `\x1c-\x1f`
# y `\x85`, que Python si.
#
# Y es `isspace()` y no un set mas chico porque el corrector viejo era
# `str.strip()` en los dos runners: recortar menos ENDURECE, hace fallar casos
# que pasaban, sobre conteos que ya viajaron al CTR. El caso realista no es
# teorico — el docente pega el `expected_output` desde Word y le entra un
# espacio duro (` `).
#
# Aca vivia una constante `_BLANCOS_FINALES = " \t\f\v"` de un intento anterior
# que quedo MUERTA (cero referencias) cuando la paridad se resolvio al reves:
# alineando el JS a `isspace()` en vez de achicar los dos. Su comentario decia
# "no `str.rstrip()` sin argumentos" justo al lado del `rstrip()` sin argumentos
# de abajo, o sea que prohibia exactamente lo que el codigo hace y lo que hoy es
# correcto. Se borro; si volves a necesitar un set explicito de este lado,
# ordenalo con el gemelo primero.


def normalize_output(text: str) -> str:
    """Normaliza una salida para compararla. Funcion PURA.

    1. Unifica los fines de linea (``\\r\\n`` y ``\\r`` sueltos) a ``\\n``.
    2. Recorta los blancos al final de CADA linea.
    3. Descarta las lineas en blanco del final.

    Lo que NO se toca, a proposito: mayusculas/minusculas, tildes, espacios
    INTERNOS de una linea y lineas en blanco INTERMEDIAS. Eso es contenido que
    el alumno decidio imprimir; tolerarlo seria corregir mal, no corregir menos
    literal. Las tildes son la unica que el docente puede relajar, caso por caso,
    con ``ignorar_tildes`` (ver ``quitar_tildes``); por defecto siguen contando.

    Se descartan las lineas en blanco de los DOS extremos, no solo las del
    final. La comparacion anterior (``strip()`` sobre el texto entero) tambien
    perdonaba las iniciales, y quedarse corto endurecia el corrector: un caso
    que pasaba solo por eso empezaba a fallar.

    El error no es simetrico. Endurecer perjudica al alumno; mantener la
    tolerancia vieja no perjudica a nadie. Y hay conteos que YA viajaron al CTR
    con el criterio viejo — cambiar veredictos al re-correr seria reescribir
    evidencia de la tesis.
    """
    lineas = [
        linea.rstrip() for linea in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    while lineas and lineas[-1] == "":
        lineas.pop()
    while lineas and lineas[0] == "":
        lineas.pop(0)
    if lineas:
        lineas[0] = lineas[0].lstrip()
    return "\n".join(lineas)


# Marcas diacriticas combinantes, U+0300-U+036F. El MISMO rango que
# `DIACRITICOS` en `packages/contracts/src/comparacionSalida.ts`.
_DIACRITICOS = re.compile("[̀-ͯ]")


def quitar_tildes(text: str) -> str:
    """Quita los diacriticos: NFD, borrar U+0300-U+036F, NFC. Funcion PURA.

    Gemelo OBLIGADO de ``quitarTildes`` del lado TS (change
    ``ignorar-tildes-en-tests``). ``a`` con tilde, ``u`` con dieresis y sus
    mayusculas pasan a la letra sola, sin tocar la caja; la ``ñ`` pasa a ``n``
    (decision de producto del 09/12/2026: con la opcion prendida, "año" ==
    "ano"). Solo ese RANGO y no la categoria ``Mn`` entera: asi el resultado no
    depende de que ``unicodedata`` y el ICU del navegador clasifiquen igual los
    caracteres raros. La paridad la fija ``tests/fixtures/paridad-salida.json``.
    """
    return unicodedata.normalize("NFC", _DIACRITICOS.sub("", unicodedata.normalize("NFD", text)))


def outputs_match(actual: str, expected: str, *, ignorar_tildes: bool = False) -> bool:
    """``True`` si la salida obtenida equivale a la esperada. Funcion PURA.

    Con ``ignorar_tildes`` (opcion del caso) se comparan las dos salidas ya
    normalizadas sin diacriticos. Sin ella, el criterio de siempre.

    Solo compara. La decision de si hay algo que comparar (``expected_output``
    ``None`` significa "con terminar bien alcanza", caso ``junit_assert``) se
    toma antes de llamar acá — esa semantica NO se comparte con el navegador,
    donde el mismo nulo significa "no imprime nada". Lo unico compartido, y lo
    unico que tiene que estar en paridad, es la normalizacion.
    """
    a = normalize_output(actual)
    e = normalize_output(expected)
    if ignorar_tildes:
        return quitar_tildes(a) == quitar_tildes(e)
    return a == e


# comparacion-ignora-el-prompt-del-input NO llega hasta aca. El prompt de un
# `Scanner` de Java es un `System.out.print(...)` COMUN, indistinguible por
# construccion de cualquier otro print — a diferencia del `input(prompt)` de
# Python, que es UNA llamada que el shim de Pyodide intercepta y separa antes
# de llegar a este comparador. `run.stdout` (arriba, en `to_sandbox_result`)
# sigue siendo la salida CRUDA del contenedor, prompt incluido. Si un dia un
# ejercicio de Java reporta el mismo sintoma, esto no lo arregla: hace falta
# otra decision, declarada en la change `comparacion-ignora-el-prompt-del-input`.


def to_sandbox_result(
    run: DockerRunResult, expected_output: str | None, *, ignorar_tildes: bool = False
) -> SandboxResult:
    """Traduce la corrida cruda al tipo comun del servicio.

    La comparacion contra `expected_output` se hace acá y no en el contenedor: el
    contenedor solo ejecuta, la evaluacion es nuestra. Judge0 lo hacia adentro;
    hacerlo afuera es mas simple de auditar.
    """
    if run.timed_out:
        return SandboxResult(
            status=SandboxStatus.TIME_LIMIT_EXCEEDED,
            stdout=run.stdout,
            stderr=run.stderr,
            compile_output="",
            time_seconds=settings.execution_wall_time_limit_seconds,
            memory_kb=None,
        )

    if run.compile_failed:
        return SandboxResult(
            status=SandboxStatus.COMPILATION_ERROR,
            stdout="",
            stderr="",
            # javac escribe a stdout por como se arma el comando.
            compile_output=run.stdout or run.stderr,
            time_seconds=None,
            memory_kb=None,
        )

    if run.exit_code != 0:
        # El programa compilo pero termino mal: excepcion, exit() distinto de 0,
        # o lo mato el limite de memoria.
        return SandboxResult(
            status=SandboxStatus.RUNTIME_ERROR_NZEC,
            stdout=run.stdout,
            stderr=run.stderr,
            compile_output="",
            time_seconds=None,
            memory_kb=None,
        )

    # Corrio bien. Si el caso declara salida esperada, se compara con
    # `outputs_match` — mismo criterio, caracter por caracter, que el runner de
    # Pyodide del web-student (ver el comentario de `normalize_output`).
    if expected_output is not None:
        ok = outputs_match(run.stdout, expected_output, ignorar_tildes=ignorar_tildes)
        status = SandboxStatus.ACCEPTED if ok else SandboxStatus.WRONG_ANSWER
    else:
        # Sin `expected` no hay nada que comparar: que haya terminado con exito
        # es el criterio (caso `junit_assert`, donde el assert que falla hace
        # que el programa termine con codigo distinto de cero).
        status = SandboxStatus.ACCEPTED

    return SandboxResult(
        status=status,
        stdout=run.stdout,
        stderr=run.stderr,
        compile_output="",
        time_seconds=None,
        memory_kb=None,
    )
