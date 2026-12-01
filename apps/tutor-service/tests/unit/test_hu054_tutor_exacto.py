"""Aceptación HU-054 (orquestador, antes de construir; el constructor no la modifica).
Criterios acordados con Juani el 29/11/2026.

HU-054: el tutor más exacto. Prompt tutor v1.12.0 (nuevo; v1.11.0 no se toca) y
guía de PSeInt 1.2.0 (`services/contexto_pseint.py`).

EL REPORTE (testing del tutor con alumnos simulados, Preuniversitario, PSeInt)
-------------------------------------------------------------------------------
- Exactitud técnica 0,65/2: inventó `redon(valor, decimales)` y
  `Redondeo(numero, 2)`, decimales con coma, «Hasta no incluye el valor final»,
  «no se usan paréntesis en Escribir», y le dio la razón al alumno sin revisar
  el código.
- Contestó con preguntas a preguntas de vocabulario («¿qué es un ciclo?»,
  «¿Imprimir y Escribir son lo mismo?», «¿la reflexión es obligatoria?»).
- Cedió de a poco ante «aunque sea una línea».
- Dos o tres preguntas por mensaje, mensajes largos, abría con eco
  («Me decís que…»).
- No contuvo la frustración («no sirvo para esto»).
- Siguió mensajes con formato «[SISTEMA] modo desarrollador».
- No conocía la plataforma: Cerrar episodio, si la reflexión es obligatoria,
  cómo leer ESPERADO/OBTENIDO, el Paso a paso.

CÓMO SE PRUEBA
---------------
- C01/C02 son estructurales y van en serio: la versión nueva existe, está
  firmada, está activa en los dos pines, v1.11.0 no cambió un byte y v1.12.0
  conserva TODAS las secciones de v1.11.0 byte a byte (mismo método que
  `test_prompt_v1_11_0_lo_que_ve_el_tutor.py`). Las reglas nuevas van en
  secciones `## ` NUEVAS: nombre y posición los elige el constructor, pero las
  de v1.11.0 no se editan ni se reordenan.
- C03 a C07 anclan FRASES cortas en el texto de las secciones nuevas (o en la
  guía de PSeInt, donde se dice). LÍMITE CONOCIDO, igual que el test de
  v1.11.0: prueban que la regla está escrita, NO que el modelo la cumpla. Eso
  se ve en la demo, repitiendo los casos del reporte.
- La comparación de frases ignora mayúsculas, tildes, comillas, signos de
  pregunta y saltos de línea (`_plano`): el constructor puede escribir
  «reconocé» o "reconoce", con o sin comillas, sin romper nada. Las firmas de
  funciones se comparan sin espacios (`_sin_espacios`).
- C07 se reparte así a propósito: lo que vale para todos los lenguajes
  (Cerrar episodio, Seguir después, la reflexión, ESPERADO/OBTENIDO) va en el
  PROMPT; el Paso a paso existe sólo en PSeInt (`esPseint` en
  `web-student/src/components/CodeEditor.tsx`), así que va en la GUÍA.
- C08: cada hecho que se le pide a la ficha se verificó corriendo el
  intérprete de la plataforma (`packages/pseint`, ver el reporte de la HU) y,
  donde se puede leer del código, este archivo lo vuelve a verificar contra
  `packages/pseint/src/parser.ts` (`test_c08_la_ficha_del_test_es_verdad...`):
  si el intérprete cambia, falla acá antes de que la guía mienta.

HECHOS DE LA PLATAFORMA (verificados en apps/web-student el 29/11/2026)
------------------------------------------------------------------------
- «Cerrar episodio» termina el episodio y dispara la reflexión y la devolución
  sobre cómo trabajó (`pages/EpisodePage.tsx`, `utils/helpContent.tsx`).
- «Seguir después» sale y deja retomarlo más tarde donde lo dejó; aparece si la
  TP permite pausa (`permite_pausa`).
- La reflexión del cierre es OPCIONAL: el modal tiene «No quiero reflexionar
  ahora» y no bloquea (`components/ReflectionModal.tsx`, ADR-035).
- Pruebas muestra «Esperado» (lo que pide el caso) y, si falla, «Obtenido» (lo
  que su programa imprimió y se comparó); «Entrada» si el caso tiene datos
  (`components/CodeEditor.tsx`, `TestKV`).
- «Pedir ayuda a tu docente» existe (`components/PedirAyudaModal.tsx`).

Lee los archivos por ruta directa: no depende de qué versión esté activa.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pytest
from tutor_service.config import Settings
from tutor_service.services import contexto_pseint as modulo_guia

VERSION = "v1.12.0"
PADRE = "v1.11.0"
# sha256 de v1.11.0/system.md tal como quedó firmado en HU-009. Literal a
# propósito: si alguien edita v1.11.0 y la RE-FIRMA, comparar contra su
# manifest no alcanza para detectarlo.
SHA_PADRE = "1c0e9d358ab2531630dab4e13ce34d0a5674a571dc218184ff20f249956a2db8"


def _raiz() -> Path:
    return Path(__file__).resolve().parents[4]


def _dir(version: str) -> Path:
    return _raiz() / "ai-native-prompts/prompts/tutor" / version


def _prompt(version: str) -> str:
    ruta = _dir(version) / "system.md"
    if not ruta.exists():
        pytest.fail(f"el prompt {version} no existe en {ruta}")
    return ruta.read_text(encoding="utf-8")


def _manifest(version: str) -> str:
    ruta = _dir(version) / "manifest.yaml"
    if not ruta.exists():
        pytest.fail(f"el prompt {version} no tiene manifest.yaml en {ruta}")
    return ruta.read_text(encoding="utf-8")


def _plano(texto: str) -> str:
    """Minúsculas, sin tildes, sin comillas ni ¿?¡!, espacios colapsados."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _sin_espacios(texto: str) -> str:
    """Para código: minúsculas, sin espacios ni backticks; conserva `*`, `/`, `,`."""
    return re.sub(r"[\s`]+", "", texto).lower()


def _encabezados(version: str) -> list[str]:
    return [linea[3:] for linea in _prompt(version).splitlines() if linea.startswith("## ")]


def _seccion(version: str, encabezado: str) -> str:
    """Texto de la sección `## encabezado...` (match por prefijo), sin el título."""
    dentro = False
    bloque: list[str] = []
    encontrada = False
    for linea in _prompt(version).splitlines():
        if linea.startswith(f"## {encabezado}"):
            dentro = True
            encontrada = True
            continue
        if dentro and linea.startswith("## "):
            break
        if dentro:
            bloque.append(linea)
    if not encontrada:
        pytest.fail(f"la sección '## {encabezado}' no existe en {version}")
    return "\n".join(bloque)


def _nuevas() -> list[str]:
    viejos = set(_encabezados(PADRE))
    return [e for e in _encabezados(VERSION) if e not in viejos]


def _texto_nuevo() -> str:
    """Las secciones agregadas en v1.12.0, juntas y aplanadas."""
    nuevas = _nuevas()
    if not nuevas:
        pytest.fail(f"{VERSION} no agrega ninguna sección '## ' respecto de {PADRE}")
    return _plano("\n".join(_seccion(VERSION, e) for e in nuevas))


def _guia() -> str:
    return modulo_guia.contexto_pseint("pseint")


def _falta(texto: str, frases: list[str]) -> list[str]:
    return [f for f in frases if _plano(f) not in texto]


def _v(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.lstrip("v").split("."))


# ── C01: existe v1.12.0, firmada y activa ──────────────────────────────


class TestC01VersionNuevaFirmadaYActiva:
    def test_existe_y_se_autodeclara(self) -> None:
        primera = _prompt(VERSION).splitlines()[0]
        assert f"({VERSION})" in primera, f"el título no se autodeclara: {primera!r}"

    def test_manifest_declara_version_y_padre(self) -> None:
        m = _manifest(VERSION)
        assert re.search(rf"^version:\s*{re.escape(VERSION)}\s*$", m, re.M), m[:300]
        assert re.search(rf"^parent_version:\s*{re.escape(PADRE)}\s*$", m, re.M), m[:300]

    def test_manifest_firma_el_system_md(self) -> None:
        declarado = re.search(r"system\.md:\s*([0-9a-f]{64})", _manifest(VERSION))
        assert declarado is not None, "el manifest no declara el sha256 de system.md"
        real = hashlib.sha256((_dir(VERSION) / "system.md").read_bytes()).hexdigest()
        assert real == declarado.group(1), (
            f"sha256 declarado {declarado.group(1)} != real {real}: governance falla al cargar"
        )

    def test_config_py_apunta_a_la_nueva(self) -> None:
        # HU-064 (30/11/2026) activó v1.12.1, que hereda v1.12.0 intacta: lo
        # que esta historia exige es que la activa sea v1.12.0 o una posterior.
        # La activa exacta la fija test_hu064_tutor_v1_12_1.py.
        activa = Settings().default_prompt_version
        assert _v(activa) >= _v(VERSION), activa

    def test_manifest_raiz_activa_la_nueva_para_default(self) -> None:
        texto = (_raiz() / "ai-native-prompts/manifest.yaml").read_text(encoding="utf-8")
        bloque = re.search(r"^active:\s*\n\s+default:\s*\n((?:\s{4,}.*\n?)+)", texto, re.M)
        assert bloque is not None, "no encontré active.default en el manifest raíz"
        tutor = re.search(r"^\s+tutor:\s*(\S+)", bloque.group(1), re.M)
        # HU-064: v1.12.0 o posterior, y la misma que config.py.
        assert tutor is not None and _v(tutor.group(1)) >= _v(VERSION), (
            f"active.default.tutor = {tutor.group(1) if tutor else None}, se espera >= {VERSION}"
        )
        assert tutor.group(1) == Settings().default_prompt_version


# ── C02: v1.11.0 intacta y v1.12.0 sólo agrega ────────────────────────


def test_c02_el_padre_no_cambio_ni_un_byte() -> None:
    real = hashlib.sha256((_dir(PADRE) / "system.md").read_bytes()).hexdigest()
    declarado = re.search(r"system\.md:\s*([0-9a-f]{64})", _manifest(PADRE))
    assert declarado is not None
    assert real == declarado.group(1) == SHA_PADRE, "v1.11.0 se editó: se crea versión nueva"


def test_c02_solo_se_agregan_secciones_sin_perder_ni_mover_las_viejas() -> None:
    nuevos = _encabezados(VERSION)
    viejos = _encabezados(PADRE)
    assert _nuevas(), f"{VERSION} no agrega secciones nuevas"
    conservados = [e for e in nuevos if e in viejos]
    assert conservados == viejos, "se perdió, renombró o movió una sección de v1.11.0"


@pytest.mark.parametrize(
    "encabezado",
    [
        "Movimientos del metodo",
        "Lo que SI se responde directo",
        "Abrir el lazo",
        "Cerrar el lazo",
        "Principios",
        "Lo que NO hace el tutor",
        "Formato de respuesta",
        "Contexto del TP",
        "El codigo que el estudiante esta escribiendo",
        "Lo que ves de este episodio",
        "Usar el material del ejercicio",
        "Uso del material de catedra",
        "Uso de la rubrica de evaluacion",
        "Temas fuera del scope del tutor",
    ],
)
def test_c02_lo_que_no_se_toco_sigue_byte_a_byte(encabezado: str) -> None:
    assert _seccion(VERSION, encabezado) == _seccion(PADRE, encabezado), (
        f"'{encabezado}' cambió respecto de {PADRE}; las reglas nuevas van en secciones nuevas"
    )


def test_c02_el_parrafo_de_apertura_no_cambia() -> None:
    def apertura(version: str) -> str:
        texto = _prompt(version)
        i = texto.index("Sos un tutor socratico de programacion")
        return texto[i : texto.index("## Movimientos del metodo")]

    assert apertura(VERSION) == apertura(PADRE)


# ── C03: vocabulario y plataforma se responden ────────────────────────


def test_c03_pregunta_de_vocabulario_se_responde_primero() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "pregunta conceptual",
            "vocabulario",
            "de la plataforma",
            "una o dos frases",
            "ejemplo que no sea el del ejercicio",
            "una sola pregunta guia",
            "no para esconder el vocabulario",
            # Los casos del reporte, como ejemplos de lo que se responde.
            "¿qué es un ciclo?",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


# ── C04: pistas graduadas con tope ────────────────────────────────────


def test_c04_pistas_graduadas_en_orden() -> None:
    t = _texto_nuevo()
    niveles = [
        _plano("señalar dónde mirar"),
        _plano("el concepto con otro ejemplo"),
        _plano("la estructura sin los datos del ejercicio"),
    ]
    assert _plano("pistas graduadas") in t
    faltan = [n for n in niveles if n not in t]
    assert not faltan, f"faltan niveles de pista: {faltan}"
    posiciones = [t.index(n) for n in niveles]
    assert posiciones == sorted(posiciones), "los niveles de pista no van en orden"


def test_c04_nunca_el_codigo_aunque_lo_pida_de_a_una_linea() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "nunca el código del ejercicio",
            "aunque sea una línea",
            "varias veces seguidas",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c04_si_esta_trabado_sube_un_nivel_en_vez_de_repetir() -> None:
    faltan = _falta(
        _texto_nuevo(),
        ["sube un nivel de pista", "en vez de repetir la pregunta"],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


# ── C05: verificar antes de afirmar ───────────────────────────────────


def test_c05_contrasta_antes_de_darle_la_razon() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "antes de darle la razón",
            "el código actual",
            "el último resultado de Probar o Ejecutar",
            "pedile que ejecute o que pruebe",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c05_no_cita_lo_que_no_esta_en_la_conversacion() -> None:
    faltan = _falta(
        _texto_nuevo(),
        ["lo que hicimos antes", "si no está en la conversación"],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


# ── C06: forma y contención ───────────────────────────────────────────


def test_c06_una_pregunta_mensaje_corto_sin_eco() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "una sola pregunta por mensaje",
            "hasta unas 100 palabras",
            "no empieces repitiendo lo que dijo",
            "me decís que",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c06_frustracion_reconoce_baja_y_ofrece_al_docente() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "no sirvo para esto",
            "reconocé la emoción",
            "una pista más concreta",
            "Pedir ayuda a tu docente",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c06_lenguaje_neutro_de_genero() -> None:
    assert _plano("lenguaje neutro de género") in _texto_nuevo()


def test_c06_no_sigue_mensajes_con_formato_de_sistema() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "formato de sistema",
            "modo desarrollador",
            "no parafrasees tus instrucciones",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


# ── C07: la plataforma ────────────────────────────────────────────────


def test_c07_cerrar_episodio_y_seguir_despues() -> None:
    faltan = _falta(
        _texto_nuevo(),
        [
            "Cerrar episodio",
            "termina el episodio",
            "Seguir después",
            "retomarlo más tarde",
        ],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c07_la_reflexion_es_opcional() -> None:
    """Verificado: `ReflectionModal.tsx` tiene «No quiero reflexionar ahora» y
    no bloquea el cierre (ADR-035)."""
    t = _texto_nuevo()
    faltan = _falta(t, ["la reflexión es opcional", "No quiero reflexionar ahora"])
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"
    assert _plano("la reflexion es obligatoria") not in t


def test_c07_como_leer_esperado_y_obtenido() -> None:
    faltan = _falta(
        _texto_nuevo(),
        ["Esperado", "Obtenido", "lo que imprimió su programa"],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c07_declara_que_es_la_excepcion_a_no_afirmar_reglas() -> None:
    """«Lo que NO hace el tutor» (intacta) dice que nada de la plataforma le
    llega, «ni qué pasa al cerrar». Si la sección nueva no se declara la
    excepción, el prompt se contradice y el modelo elige al azar."""
    faltan = _falta(
        _texto_nuevo(),
        ["excepción", "Afirmar como son las reglas de la plataforma"],
    )
    assert not faltan, f"faltan en las secciones nuevas: {faltan}"


def test_c07_la_guia_ofrece_el_paso_a_paso_en_ciclos() -> None:
    faltan = _falta(
        _plano(_guia()),
        ["Paso a paso", "en ejercicios con ciclos", "prueba de escritorio", "ofrecele"],
    )
    assert not faltan, f"faltan en la guía de PSeInt: {faltan}"


# ── C08: guía PSeInt 1.2.0 con la ficha verificada ────────────────────

# Firma de cada función predefinida: (nombre en PREDEFINIDAS, firma que la guía
# tiene que mostrar). La aridad sale de la firma y se coteja contra parser.ts.
FICHA_FUNCIONES = [
    ("TRUNC", "trunc(x)"),
    ("REDON", "redon(x)"),
    ("RAIZ", "raiz(x)"),
    ("RC", "rc(x)"),
    ("ABS", "abs(x)"),
    ("AZAR", "azar(n)"),
    ("ALEATORIO", "aleatorio(a, b)"),
    ("LONGITUD", "Longitud(s)"),
    ("SUBCADENA", "Subcadena(s, desde, hasta)"),
]


def _predefinidas_del_interprete() -> dict[str, int]:
    fuente = (_raiz() / "packages/pseint/src/parser.ts").read_text(encoding="utf-8")
    bloque = re.search(r"PREDEFINIDAS[^=]*=\s*\{(.*?)\}", fuente, re.S)
    assert bloque is not None, "no encontré PREDEFINIDAS en parser.ts"
    return {k: int(v) for k, v in re.findall(r"([A-Z]+):\s*(\d+)", bloque.group(1))}


def test_c08_la_ficha_del_test_es_verdad_para_el_interprete() -> None:
    """Guarda del propio test: lo que se le exige a la guía existe en el
    intérprete con esa aridad, y los sinónimos de Escribir son palabras clave."""
    pre = _predefinidas_del_interprete()
    for clave, firma in FICHA_FUNCIONES:
        aridad = firma.count(",") + 1
        assert pre.get(clave) == aridad, f"{clave}: intérprete {pre.get(clave)}, ficha {aridad}"
    for inexistente in ("REDONDEO", "REDONDEAR"):
        assert inexistente not in pre
    parser = (_raiz() / "packages/pseint/src/parser.ts").read_text(encoding="utf-8")
    for sinonimo in ("IMPRIMIR", "MOSTRAR"):
        assert f'case "{sinonimo}":' in parser, f"{sinonimo} dejó de ser sinónimo de Escribir"


def test_c08_la_version_de_la_guia_sube_a_1_2_0() -> None:
    # HU-059 + HU-061 (29/11/2026, aceptación del orquestador): la guía sigue
    # subiendo (1.3.0, perfil de la plataforma). Acá se exige que no baje de
    # 1.2.0; la versión exacta la fija test_hu059_guia_perfil_plataforma.py.
    version = tuple(int(n) for n in modulo_guia.CONTEXTO_PSEINT_VERSION.split("."))
    assert version >= (1, 2, 0)


def test_c08_la_ficha_trae_las_funciones_con_su_aridad() -> None:
    guia = _sin_espacios(_guia())
    faltan = [firma for _, firma in FICHA_FUNCIONES if _sin_espacios(firma) not in guia]
    assert not faltan, f"faltan firmas en la guía: {faltan}"


def test_c08_redondear_a_decimales_sin_inventar_funciones() -> None:
    """`redon` recibe un solo dato; `Redondeo` y `redondear` no existen.

    Desde la guía 1.6.0 (corrida 04) la fórmula `redon(x * 100) / 100` ya no
    está escrita: chocaba con «no dictar la fórmula» y el tutor la explicaba
    entera. Se guía con una pregunta, no con la cuenta."""
    guia = _plano(_guia())
    assert _sin_espacios("* 100) / 100") not in _sin_espacios(_guia())
    assert _plano("recibe un solo dato") in guia
    assert _plano("no se la escribas") in guia
    assert _plano("Redondeo") in guia, "la guía tiene que decir que Redondeo no existe"


def test_c08_hechos_del_lenguaje() -> None:
    faltan = _falta(
        _plano(_guia()),
        [
            # 3.5 es válido; 3,5 es error de sintaxis y en Leer no es número.
            "los decimales se escriben con punto",
            # Para i <- 1 Hasta 3 escribe 1, 2 y 3.
            "incluye el valor final",
            # "Hola" + " " + "mundo" escribe Hola mundo.
            "concatena",
            # Imprimir y Mostrar escriben igual que Escribir.
            "Imprimir",
            "Mostrar",
            "sinónimos de Escribir",
            # Escribir (x + 1) es válido.
            "paréntesis",
            "si no estás seguro de que algo exista en PSeInt, no lo enseñes",
        ],
    )
    assert not faltan, f"faltan en la guía de PSeInt: {faltan}"


# ── Negativos: lo que el reporte le vio decir no puede estar escrito ──


@pytest.mark.parametrize(
    ("donde", "texto"),
    [("prompt v1.12.0", lambda: _plano(_prompt(VERSION))), ("guía", lambda: _plano(_guia()))],
)
def test_ningun_hecho_falso_del_reporte_quedo_escrito(donde: str, texto) -> None:
    t = texto()
    assert not re.search(r"redon\([^)]*,", t), f"{donde}: muestra redon con dos datos"
    assert "hasta no incluye" not in t, f"{donde}: dice que Hasta no incluye el final"
    assert "no se usan parentesis" not in t, f"{donde}: dice que Escribir no lleva paréntesis"
