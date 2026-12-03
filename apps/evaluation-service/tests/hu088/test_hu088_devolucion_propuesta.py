"""Aceptación HU-088, lado servidor (orquestador, antes de construir; el
constructor no la modifica).

Reunión docente del 03/12/2026 (pedido de Neyén): «Corregir con IA» ya propone
la nota y un comentario por criterio, pero la «Devolución para el alumno» (el
texto general que lee el alumno, obligatorio para calificar) arranca vacía y el
docente la escribe a mano en cada entrega. Juani: que la IA proponga también
ese texto.

DISEÑO PEDIDO (el contrato que fijan estas pruebas)
---------------------------------------------------
- Un pedido APARTE a la IA, a partir de las correcciones ya terminadas de la
  entrega. NO cambia cómo se corrige ni cómo se calcula la nota (el prompt
  `correccion/v1.0.0` y `nota_desde_criterios` no se tocan) y no se guarda
  nada: es un borrador que el docente edita.
- Prompt versionado nuevo `ai-native-prompts/prompts/devolucion/v1.0.0/`
  (`system.md` + `manifest.yaml` con el sha256 del `system.md`, como el de
  `correccion`). Le habla al alumno de vos, en castellano rioplatense, sin
  inventar nada que no esté en las correcciones.
- Servicio `evaluation_service/services/devolucion_propuesta.py`:
      async def proponer_devolucion(*, tenant_id, materia_id, ejercicios,
                                    gateway=None, governance=None) -> dict
  `ejercicios` es una lista de dicts `{"orden", "titulo", "nota_100",
  "desglose"}` (el `desglose` de cada corrección `done`, con `nombre`,
  `puntaje`, `puntaje_max`, `justificacion`). Devuelve
  `{"texto", "prompt_version", "modelo"}` o, si no puede,
  `{"error_code", "error_detail"}`. NUNCA levanta. Sin ejercicios no llama a
  la IA (`error_code="SIN_CORRECCIONES"`).
- Endpoint `POST /api/v1/entregas/{entrega_id}/devolucion-propuesta`, con el
  mismo control de acceso que `POST .../correccion-ia` (docente de la
  comisión). Toma las correcciones `done` vigentes de la entrega y responde
  `{"texto": ...}`; sin correcciones terminadas responde 409.

C01  El servicio manda a la IA el prompt `devolucion` y, en el mensaje, las
     justificaciones de cada criterio y el título de cada ejercicio.
C02  Devuelve el texto de la IA (recortado), con prompt_version y modelo.
C03  El endpoint existe en la app.
C04  El prompt existe y su manifest firma el sha256 del system.md.
N01  Sin ejercicios no llama a la IA.
N02  Si la IA falla, devuelve error_code y no levanta.
N03  Una respuesta vacía de la IA es un error, no un texto vacío.
N04  La corrección no cambia: `correccion_nativa` sigue con `v1.0.0`.
"""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

RAIZ = Path(__file__).resolve().parents[4]

EJERCICIOS = [
    {
        "orden": 1,
        "titulo": "Par o impar",
        "nota_100": 70,
        "desglose": [
            {
                "nombre": "Produce la salida esperada",
                "puntaje": 3,
                "puntaje_max": 5,
                "justificacion": "Con 0 muestra «impar»: no contempla el cero.",
            },
            {
                "nombre": "Usa condicionales",
                "puntaje": 4,
                "puntaje_max": 5,
                "justificacion": "Usa Si-SiNo bien anidado.",
            },
        ],
    },
    {
        "orden": 2,
        "titulo": "Mayor de tres",
        "nota_100": 100,
        "desglose": [
            {
                "nombre": "Produce la salida esperada",
                "puntaje": 5,
                "puntaje_max": 5,
                "justificacion": "Pasa todos los casos, incluso los empates.",
            }
        ],
    },
]


def _modulo():
    try:
        return importlib.import_module("evaluation_service.services.devolucion_propuesta")
    except ModuleNotFoundError as e:  # pragma: no cover - el fallo esperado antes de construir
        pytest.fail(f"falta services/devolucion_propuesta.py: {e}")


class _Gov:
    def __init__(self) -> None:
        self.pedidos: list[tuple[str, str]] = []

    async def get_prompt(self, name: str, version: str) -> Any:
        from evaluation_service.services.clients import PromptConfig

        self.pedidos.append((name, version))
        return PromptConfig(name=name, version=version, content="SISTEMA", hash="h" * 64)


class _Gw:
    def __init__(
        self, contenido: str = "  ¡Buen trabajo! Revisá el caso del cero.  ", falla: bool = False
    ):
        self.llamadas: list[dict[str, Any]] = []
        self.contenido = contenido
        self.falla = falla

    async def complete(self, **kw: Any) -> Any:
        from evaluation_service.services.clients import AIGatewayError, CompleteResult

        self.llamadas.append(kw)
        if self.falla:
            raise AIGatewayError("gateway caído")
        return CompleteResult(
            content=self.contenido,
            model="modelo-x",
            provider="p",
            input_tokens=10,
            output_tokens=10,
            cost_usd=0.0,
        )


async def _proponer(ejercicios: list[dict[str, Any]], gw: _Gw, gov: _Gov) -> dict[str, Any]:
    m = _modulo()
    return await m.proponer_devolucion(
        tenant_id=uuid4(),
        materia_id=uuid4(),
        ejercicios=ejercicios,
        gateway=gw,
        governance=gov,
    )


@pytest.mark.asyncio
async def test_c01_manda_prompt_devolucion_y_las_justificaciones() -> None:
    gw, gov = _Gw(), _Gov()
    await _proponer(EJERCICIOS, gw, gov)
    assert gov.pedidos and gov.pedidos[0][0] == "devolucion"
    assert len(gw.llamadas) == 1
    mensajes = gw.llamadas[0]["messages"]
    assert mensajes[0]["content"] == "SISTEMA"
    usuario = " ".join(m["content"] for m in mensajes if m["role"] == "user")
    assert "no contempla el cero" in usuario
    assert "Pasa todos los casos" in usuario
    assert "Par o impar" in usuario
    assert "Mayor de tres" in usuario


@pytest.mark.asyncio
async def test_c02_devuelve_el_texto_con_procedencia() -> None:
    r = await _proponer(EJERCICIOS, _Gw(), _Gov())
    assert r.get("texto") == "¡Buen trabajo! Revisá el caso del cero."
    assert "devolucion" in str(r.get("prompt_version"))
    assert r.get("modelo") == "modelo-x"
    assert "error_code" not in r


def test_c03_el_endpoint_existe() -> None:
    from evaluation_service.main import app

    # `app.routes` no sirve: con FastAPI 0.139 cada include_router queda
    # envuelto y no lista sus rutas (misma trampa que HU-033 y HU-068).
    rutas = app.openapi()["paths"]
    assert "post" in rutas.get("/api/v1/entregas/{entrega_id}/devolucion-propuesta", {})


def test_c04_prompt_versionado_y_firmado() -> None:
    carpeta = RAIZ / "ai-native-prompts" / "prompts" / "devolucion" / "v1.0.0"
    system = carpeta / "system.md"
    manifest = carpeta / "manifest.yaml"
    assert system.is_file(), "falta prompts/devolucion/v1.0.0/system.md"
    assert manifest.is_file(), "falta prompts/devolucion/v1.0.0/manifest.yaml"
    sha = hashlib.sha256(system.read_bytes()).hexdigest()
    assert sha in manifest.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_n01_sin_ejercicios_no_llama_a_la_ia() -> None:
    gw = _Gw()
    r = await _proponer([], gw, _Gov())
    assert gw.llamadas == []
    assert r.get("error_code") == "SIN_CORRECCIONES"


@pytest.mark.asyncio
async def test_n02_si_la_ia_falla_no_levanta() -> None:
    r = await _proponer(EJERCICIOS, _Gw(falla=True), _Gov())
    assert r.get("error_code")
    assert "texto" not in r


@pytest.mark.asyncio
async def test_n03_respuesta_vacia_es_error() -> None:
    r = await _proponer(EJERCICIOS, _Gw(contenido="   "), _Gov())
    assert r.get("error_code")
    assert not r.get("texto")


def test_n04_la_correccion_no_cambia() -> None:
    from evaluation_service.services import correccion_nativa

    assert correccion_nativa.PROMPT_NAME == "correccion"
    assert correccion_nativa.PROMPT_VERSION == "v1.0.0"
