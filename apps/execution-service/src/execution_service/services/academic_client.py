"""Cliente del academic-service: trae la definicion COMPLETA del ejercicio.

Con los casos OCULTOS incluidos — que es el punto entero de ejecutar
server-side. La ejecucion en el navegador no podia dar esta propiedad: para
correr un caso oculto habria que mandarselo al alumno, y ahi deja de ser oculto.

**Va DIRECTO al academic-service, no via gateway.** El gateway inyecta la
identidad del caller original (el alumno), y con esa identidad el academic-service
responde 403: el banco lo lee el staff vigente de la materia (HU-120). Este
servicio se presenta con su propio rol de service-account `execution_service`,
que esta en `FULL_CONTENT_ROLES` por la misma razon que `tutor_service`.

Contrapartida de ese privilegio: **nada de lo que se lee acá sale en la
respuesta al cliente**. Lo garantiza `to_client_payload` en `executor.py`, con
un test dedicado (tarea 3.5).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import httpx
from platform_observability import headers_de_servicio

from execution_service.auth import User
from execution_service.config import settings

# Roles con los que un usuario llega a este servicio (los de `routes/executions`).
ROLES_DE_USUARIO: frozenset[str] = frozenset(
    {"estudiante", "docente", "docente_admin", "jtp", "auxiliar", "superadmin"}
)

# Service-account propio. NO se reusa el del tutor: si mañana hay que revocarle
# el acceso a uno de los dos, tienen que ser revocables por separado.
EXECUTION_SERVICE_USER_ID = "00000000-0000-0000-0000-000000000013"


@dataclass(frozen=True)
class TestCase:
    # pytest colecta por convencion cualquier clase que empiece con `Test`.
    # Esto es un dataclass del dominio, no una suite.
    __test__ = False

    id: str
    name: str
    type: str
    code: str
    expected: str | None
    is_public: bool
    weight: float
    # Comparar la salida sin tildes y con la ñ como n (ignorar-tildes-en-tests).
    # Con default: hay quien arma `TestCase` a mano (tests, `executor`) y un caso
    # sin la opcion es el criterio de siempre.
    ignorar_tildes: bool = False


@dataclass(frozen=True)
class Ejercicio:
    id: UUID
    language: str
    inicial_codigo: str | None
    test_cases: list[TestCase]

    @property
    def public_cases(self) -> list[TestCase]:
        return [tc for tc in self.test_cases if tc.is_public]

    @property
    def hidden_cases(self) -> list[TestCase]:
        return [tc for tc in self.test_cases if not tc.is_public]


class AcademicUnavailableError(RuntimeError):
    """No se pudo leer la definicion del ejercicio.

    Es fallo de infraestructura, no del alumno: se traduce a
    `RunOutcome.INFRASTRUCTURE_FAILURE`, nunca a casos fallidos.
    """


class SinAccesoAlEjercicioError(RuntimeError):
    """El academic-service respondio 403 al leer el ejercicio como el usuario.

    Solo puede pasar con `como=`: quien pide no es staff vigente de la materia
    del ejercicio (HU-120). No es fallo de infraestructura: la ruta lo traduce
    a 403, sin gastar cuota ni encolar.
    """


class AcademicClient:
    def __init__(self, base_url: str | None = None) -> None:
        self._base_url = (base_url or settings.academic_service_url).rstrip("/")

    def _headers(self, tenant_id: UUID, como: User | None = None) -> dict[str, str]:
        if como is None:
            headers = {
                "X-User-Id": EXECUTION_SERVICE_USER_ID,
                "X-Tenant-Id": str(tenant_id),
                "X-User-Email": "execution-service@platform.internal",
                "X-User-Roles": "execution_service",
            }
        else:
            # Solo los roles de usuario: un rol de servicio que viniera en el
            # pedido no puede convertirse aca en permiso de ver el banco entero.
            roles = sorted(como.roles & ROLES_DE_USUARIO)
            headers = {
                "X-User-Id": str(como.id),
                "X-Tenant-Id": str(tenant_id),
                "X-User-Email": como.email or "usuario@platform.internal",
                "X-User-Roles": ",".join(roles),
            }
        headers.update(headers_de_servicio(settings, "execution"))
        return headers

    async def get_ejercicio(
        self, ejercicio_id: UUID, tenant_id: UUID, *, como: User | None = None
    ) -> Ejercicio:
        """Definicion del ejercicio.

        Sin `como`, se pide con la cuenta de servicio y trae los casos OCULTOS.
        Eso solo corresponde cuando la ruta ya comprobo que quien pide puede
        ejecutarlos: la corrida es del episodio de ese usuario sobre ese
        ejercicio, o la pide la correccion con IA.

        Con `como`, se pide con la identidad de ese usuario y el
        academic-service decide: el staff vigente de la materia del ejercicio
        (o cualquier staff vigente, si no tiene materia) recibe el ejercicio
        entero y el resto recibe 403 (`puede_ver_contenido_completo`, HU-120).
        Es el camino de una corrida sin episodio.

        Raises:
            SinAccesoAlEjercicioError: con `como`, el academic-service dio 403.
            AcademicUnavailableError: no respondio, el ejercicio no existe u
                otro error.
        """
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    f"{self._base_url}/api/v1/ejercicios/{ejercicio_id}",
                    headers=self._headers(tenant_id, como),
                )
        except (httpx.HTTPError, OSError) as exc:
            raise AcademicUnavailableError(
                f"academic-service no alcanzable: {type(exc).__name__}"
            ) from exc

        if resp.status_code == 403 and como is not None:
            raise SinAccesoAlEjercicioError(f"sin acceso al ejercicio {ejercicio_id}")
        if resp.status_code == 404:
            raise AcademicUnavailableError(f"ejercicio {ejercicio_id} no encontrado")
        if resp.status_code >= 400:
            raise AcademicUnavailableError(f"academic-service respondio {resp.status_code}")

        body = resp.json()
        return Ejercicio(
            id=UUID(body["id"]),
            language=body.get("language") or "python",
            inicial_codigo=body.get("inicial_codigo"),
            test_cases=[
                TestCase(
                    id=str(tc.get("id") or f"tc{i}"),
                    name=tc.get("name") or f"caso {i + 1}",
                    type=tc.get("type") or "stdin_stdout",
                    code=tc.get("code") or "",
                    expected=tc.get("expected"),
                    # Sin `is_public` explicito se asume OCULTO. El default
                    # seguro es no mostrarlo: equivocarse para el otro lado
                    # filtra la solucion.
                    is_public=bool(tc.get("is_public", False)),
                    weight=float(tc.get("weight") or 1.0),
                    # `is True` y no `bool(...)`: un "false" string del JSONB no
                    # tiene que prender la opcion. Ausente = criterio de siempre.
                    ignorar_tildes=tc.get("ignorar_tildes") is True,
                )
                for i, tc in enumerate(body.get("test_cases") or [])
            ],
        )
