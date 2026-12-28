"""Config del execution-service (ADR-059)."""

from functools import lru_cache

from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "execution-service"
    # Puerto reservado para el sandbox desde ADR-033 (que difirio la ejecucion
    # server-side pero ya le habia apartado el numero).
    service_port: int = 8013
    # Fail-closed: sin ENVIRONMENT declarado se trata como produccion (el runner
    # exige token e imagenes por digest). Desarrollo local lo declara explicito.
    environment: str = "production"
    log_level: str = "info"
    log_format: str = "json"

    # CORS — default vacio: solo el api-gateway llama server-to-server
    # (sin Origin header). Wildcard "*" prohibido por audit de seguridad.
    cors_origins: list[str] = Field(default_factory=list)
    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    # ── Sandbox (ADR-060) ────────────────────────────────────────────────────
    # El motor es un contenedor Docker efimero SIN privilegios. Judge0 quedo
    # superado por el ADR-060: exigia contenedor privilegiado y cgroups v1, que
    # es lo que obligaba a sacarlo del VPS y pagar cloud.
    #
    # Imagen con JDK. En produccion se pinea por DIGEST, no por tag: un tag
    # mutable permite que cambie el JDK bajo los pies (control C1).
    java_image: str = Field(default="eclipse-temurin:21-jdk")
    # Imagen con Python (HU-015). La usa SOLO la correccion con IA, para tener
    # el resultado real de cada caso: el "Probar" del alumno sigue en Pyodide.
    # Mismo control C1 que Java: en produccion, por digest (`PYTHON_IMAGE`).
    python_image: str = Field(default="python:3.12-slim")
    # Imagen con el interprete de PSeInt (HU-030, ADR-064): el MISMO interprete
    # TypeScript del navegador (`packages/pseint`), empaquetado en
    # `/opt/pseint/run.js`. La construye y publica en GHCR
    # `.github/workflows/pseint-sandbox.yml`. Es OPCIONAL (N06): vacia, el
    # runner arranca igual, Java y Python siguen, y la correccion de un
    # ejercicio PSeInt sale "sin ejecutar" (`lenguaje_no_disponible`). Si esta,
    # mismo control C1: por digest (`PSEINT_IMAGE`).
    pseint_image: str = Field(default="")

    # ── Runner (gate D3 del ADR-060) ─────────────────────────────────────────
    # Este servicio NO monta `/var/run/docker.sock`: ese socket es equivalente a
    # root en el host, y con el se puede crear un contenedor privilegiado que
    # monte `/`. El acceso a Docker vive en un proceso aparte —el runner— que
    # solo acepta `{source_code, stdin, language}` y arma el comando el mismo.
    #
    # Un socket-proxy NO resuelve esto: filtra por ruta, no por payload, y
    # permitir `POST /containers/create` es permitir crear uno privilegiado.
    runner_url: str = Field(default="http://127.0.0.1:8015")
    # Secreto compartido con el runner. Vacio => sin verificacion (solo dev).
    runner_token: str = Field(default="")

    # ── Limites POR CORRIDA ──────────────────────────────────────────────────
    # Explicitos, sin depender de los defaults del sandbox (tarea 3.3): los
    # defaults de Judge0 son generosos y cambian entre versiones. Es la primera
    # de las dos capas de limite del ADR-059; la segunda son las cuotas por
    # alumno, que fallan cerradas.
    execution_cpu_time_limit_seconds: float = Field(default=5.0, gt=0)
    execution_wall_time_limit_seconds: float = Field(default=10.0, gt=0)
    execution_memory_limit_kb: int = Field(default=256_000, gt=0)
    # Techo de corridas simultaneas en el runner. Compilar Java es CPU-bound:
    # pasado el techo, las corridas se pelean por los cores y mueren por
    # wall-time en vez de tardar mas. Ver el razonamiento y las mediciones en
    # `services/docker_runner.py`. Default conservador para el VPS de 4 CPUs;
    # subirlo sin medir sobre el hardware real es como se llega al precipicio.
    execution_max_concurrent_runs: int = Field(default=8, gt=0)
    execution_max_processes: int = Field(default=60, gt=0)
    # Techo de la salida que una corrida puede devolver, por flujo.
    #
    # No existia. `proc.communicate()` se traga TODO lo que el programa imprima,
    # y un bucle que escribe —el modo de falla mas comun de un alumno que
    # arranca— produce cientos de MB en los 10s de wall-time. Eso despues viaja
    # entero a Redis (TTL 600s), de ahi al navegador, y el navegador lo mete en
    # el DOM. Con 8 corridas concurrentes es una via directa a quedarse sin RAM
    # en un VPS que ya corre al 82,8% en reposo.
    #
    # 256 KiB alcanza de sobra para cualquier salida que un alumno vaya a LEER,
    # y lo que se corta se avisa con una marca visible: una salida truncada en
    # silencio es peor que una larga, porque el alumno la lee como completa.
    execution_max_output_bytes: int = Field(default=262_144, gt=0)
    # CPUs por contenedor. ANTES se derivaba de `execution_cpu_time_limit_seconds
    # / 5`, que daba 1.00 de casualidad con el default y era una trampa: subir el
    # limite de tiempo a 10s "para dar mas aire" repartia 2 CPUs por contenedor,
    # y con `execution_max_concurrent_runs=8` eso son 16 CPUs pedidas sobre las 4
    # del VPS. El techo de concurrencia medido se evaporaba sin que nadie tocara
    # el techo. Son dos limites independientes y ahora se declaran por separado.
    execution_cpu_shares: float = Field(default=1.0, gt=0)
    #
    # NO hay `execution_enable_network`. Existia como bool y **no la leia nadie**:
    # el control C2 (`--network=none`) esta fijo en `docker_runner._docker_args`.
    # Estaba bien que fuera inmutable —el codigo del alumno no debe poder salir a
    # la red bajo ninguna configuracion— pero la config mentia: cualquiera que
    # auditara creia que se prendia con un flag. Se saca para que el unico lugar
    # donde vive el control sea el lugar donde se aplica.

    # ── Habilitacion progresiva y apagado (tareas 9.2 y 9.3) ─────────────────
    # Lista de comisiones habilitadas, separadas por coma. VACIA = habilitado
    # para todas. Sirve para la puesta en produccion: se prende para UNA comision
    # antes que para todas, y si algo sale mal se saca esa sola sin tocar al
    # resto del piloto.
    execution_enabled_comisiones: str = Field(default="")
    # Interruptor general. En `false` el servicio responde 503 a toda ejecucion y
    # el editor vuelve solo al estado "ejecucion no disponible" — sin desplegar
    # nada y sin romper los episodios en curso, porque ejecutar es un agregado y
    # no un bloqueante. Es el procedimiento de apagado.
    #
    # FALLA CERRADO (default `false`), igual que el resto de este servicio: el
    # runner no arranca sin RUNNER_TOKEN, no arranca con tag mutable y las cuotas
    # fallan cerradas. Con default `true` este flag era la unica pieza que fallaba
    # ABIERTO — un deploy que no lo tocara encendia la ejecucion de codigo para el
    # piloto entero de entrada. Estaba documentado, pero un doc no frena un deploy
    # y un default si. Dev no se rompe: `EXECUTION_ENABLED=true` va en .env.example.
    execution_enabled: bool = Field(default=False)

    def comision_habilitada(self, comision_id: str | None) -> bool:
        """True si esa comision puede ejecutar.

        Sin lista configurada, todas pueden. Con lista, solo las que estan.
        """
        if not self.execution_enabled:
            return False
        permitidas = {c.strip() for c in self.execution_enabled_comisiones.split(",") if c.strip()}
        if not permitidas:
            return True
        return bool(comision_id) and comision_id in permitidas

    # ── Cuotas por alumno (D5 del design) ────────────────────────────────────
    # FALLAN CERRADAS, al reves que el resto de los limites del sistema. Si el
    # contador no responde, se rechaza: la consecuencia acá es costo real sin
    # techo, no un mensaje de chat de menos.
    redis_url: str = Field(default="redis://127.0.0.1:6379/0")
    # La unidad es el CASO ejecutado, no el pedido (ver `quotas.py`). 150 son
    # 15 "Probar" de un ejercicio de diez casos cada diez minutos.
    execution_quota_max_per_window: int = Field(default=150, gt=0)
    execution_quota_window_seconds: int = Field(default=600, gt=0)
    # Cupo APARTE para la correccion con IA (HU-108), por docente y con la
    # misma ventana: una ejecucion por ejercicio de cada entrega. Se elige por
    # el rol interno `correccion_ia`, no por rol de staff (ver `quotas.py`).
    # Eran 150 corridas (lo decidio Juani el 08/12/2026); al pasar la unidad a
    # caso ejecutado quedan 750.
    execution_quota_correccion_max_per_window: int = Field(default=750, gt=0)
    # Corridas A LA VEZ por usuario. La correccion con IA corre hasta tres en
    # paralelo con la identidad del docente (`correccion_worker` del
    # evaluation-service), asi que su tope es aparte.
    execution_max_concurrent_per_user: int = Field(default=1, gt=0)
    execution_max_concurrent_correccion: int = Field(default=3, gt=0)
    # Corridas aceptadas y sin terminar en TODO el servicio (corriendo o
    # esperando lugar en el sandbox). Pasado el tope se responde 503 en vez de
    # encolar sin limite: 8 del semaforo del runner mas 16 en espera.
    execution_max_in_flight: int = Field(default=24, gt=0)

    # Esperas, en segundos y separadas por coma, antes de volver a preguntar por
    # un episodio que el tutor-service todavia no encuentra. El CTR guarda el
    # `episodio_abierto` de forma asincrona: un alumno que ejecuta apenas abre
    # el ejercicio no puede recibir 404 por esa demora. Dos esperas = tres
    # intentos en total. Vacio = sin reintento.
    execution_episodio_reintento_esperas: str = Field(default="0.5,1.0")

    def esperas_reintento_episodio(self) -> list[float]:
        """Las esperas configuradas. Como mucho dos, de hasta 5 s cada una: el
        pedido espera con el turno del usuario tomado. Un valor que no es un
        numero positivo se descarta."""
        esperas: list[float] = []
        for parte in self.execution_episodio_reintento_esperas.split(","):
            try:
                valor = float(parte)
            except ValueError:
                continue
            if 0 < valor <= 5.0:
                esperas.append(valor)
        return esperas[:2]

    # ── Auth cross-service (A0.4) ────────────────────────────────────────────
    # Mismo patron que el resto de los servicios.
    # ANV5-AUTH-003: `require_gateway_signature` se hereda de
    # `AjustesIdentidadServicios` y sin declarar es automatico: se exige la
    # firma si hay `gateway_shared_secret` y el entorno no es de desarrollo.
    # De ahi vienen tambien los tokens por servicio emisor
    # (`internal_service_token_<emisor>`), `internal_token_solo_por_servicio`
    # y `gateway_signature_strict_startup`.
    # Transición de la firma del gateway (ANV5-AUTH-002). El gateway firma con la
    # versión 2, que cubre también el email. Con True (default) se sigue
    # aceptando la firma vieja, para desplegar los servicios antes que el
    # gateway; con firma vieja el email no se considera confiable. Pasar a
    # False cuando el gateway ya emite la versión 2.
    gateway_signature_accept_legacy: bool = Field(default=True)
    gateway_shared_secret: str = Field(default="")
    internal_service_token: str = Field(default="")

    # Origen de la definicion COMPLETA del ejercicio, con los casos ocultos.
    # El execution-service los lee sin el filtrado por visibilidad que aplica
    # el endpoint publico (tarea 3.4) — por eso pega al academic-service
    # directo y no via gateway.
    academic_service_url: str = Field(default="http://127.0.0.1:8002")
    # Destino de `tests_ejecutados` (tarea 5.1). El CTR se escribe SOLO desde
    # el tutor-service; este servicio no habla con el ctr-service directo.
    tutor_service_url: str = Field(default="http://127.0.0.1:8006")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
