"""Identidad entre servicios: token por emisor y firma del gateway exigida por
defecto (ANV5-AUTH-003, ADR-068).

Dos cosas viven acá, para que no queden copiadas en cada servicio:

1. **Cuándo se exige la firma del gateway.** ``REQUIRE_GATEWAY_SIGNATURE`` ya
   no vale ``false`` por defecto: sin declararla, la firma se exige cuando el
   servicio tiene ``GATEWAY_SHARED_SECRET`` y ``ENVIRONMENT`` no es de
   desarrollo (``firma_exigida``). Declarada (``true`` o ``false``), manda ella.

2. **Quién llama, cuando el pedido no pasa por el gateway.** Cada servicio
   emisor puede tener su propio token (``INTERNAL_SERVICE_TOKEN_<EMISOR>``) y
   manda su nombre en ``X-Internal-Service-Name``. Quien recibe compara contra
   el token de ESE emisor y le aplica una tabla escrita en código
   (``EMISORES_ACEPTADOS``): qué emisores acepta y qué roles puede declarar
   cada uno. El token único de antes (``INTERNAL_SERVICE_TOKEN``) sigue
   valiendo mientras ``INTERNAL_TOKEN_SOLO_POR_SERVICIO`` esté apagado.

Nada de esto corta un despliegue que no cargue variables nuevas: sin tokens por
emisor todo se compara contra el token compartido, igual que antes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Self

from pydantic import BaseModel, field_validator, model_validator

from platform_observability.arranque import es_desarrollo, exigir_configuracion
from platform_observability.gateway_trust import (
    SERVICE_TOKEN_HEADER,
    valid_service_token,
    verify_gateway_signature,
)

__all__ = [
    "EMISORES",
    "EMISORES_ACEPTADOS",
    "ROLES_INTERNOS",
    "SERVICE_NAME_HEADER",
    "AjustesIdentidadServicios",
    "PermisoEmisor",
    "Rechazo",
    "TokenInterno",
    "comprobar_procedencia",
    "firma_exigida",
    "headers_de_servicio",
    "nombre_de_variable",
    "tiene_token_interno",
    "verificar_token_interno",
]

logger = logging.getLogger(__name__)

# Header con el nombre del servicio emisor. Solo dice contra qué token comparar:
# sin el token de ese emisor no prueba nada. El api-gateway lo descarta de los
# pedidos de los clientes, igual que ``X-Internal-Service-Token``.
SERVICE_NAME_HEADER = "X-Internal-Service-Name"

# Servicios que llaman directo a otro servicio. Cada uno tiene su variable
# ``INTERNAL_SERVICE_TOKEN_<EMISOR>``. Un emisor nuevo se agrega acá, en
# ``AjustesIdentidadServicios`` y en ``EMISORES_ACEPTADOS``.
EMISORES = ("academic", "classifier", "content", "evaluation", "execution", "tutor")

# Roles que no son de una persona: los declara un servicio y el gateway nunca
# los emite. Todo rol que no esté acá se trata como rol de usuario.
ROLES_INTERNOS = frozenset(
    {
        "academic_service",
        "classifier_worker",
        "correccion_ia",
        "execution_service",
        "tutor_service",
    }
)


@dataclass(frozen=True)
class PermisoEmisor:
    """Qué puede declarar un emisor ante un receptor.

    ``roles_internos``: los roles de ``ROLES_INTERNOS`` que puede mandar en
    ``X-User-Roles``. ``reenvia_usuario``: si además puede reenviar la identidad
    de una persona, con roles de usuario (cualquiera fuera de ``ROLES_INTERNOS``).
    Un pedido sin roles siempre entra: no declara nada.
    """

    roles_internos: frozenset[str] = frozenset()
    reenvia_usuario: bool = False


def _permiso(*roles_internos: str, usuario: bool = False) -> PermisoEmisor:
    return PermisoEmisor(frozenset(roles_internos), usuario)


# receptor -> emisor -> permiso. Sale de lo que cada emisor hace hoy en el
# código (ver la tabla del ADR-068), no de lo que podría llegar a necesitar.
# Un emisor que no figura bajo un receptor no entra con su token propio.
EMISORES_ACEPTADOS: dict[str, dict[str, PermisoEmisor]] = {
    "academic": {
        # Lee TP, comisión, docentes y ejercicios con su cuenta; consulta la
        # inscripción con la identidad del alumno.
        "tutor": _permiso("tutor_service", usuario=True),
        # Lee el ejercicio con los casos ocultos con su cuenta, o con la
        # identidad de quien pidió la corrida (solo roles de usuario).
        "execution": _permiso("execution_service", usuario=True),
        # Consulta las comisiones de quien pide.
        "content": _permiso(usuario=True),
    },
    "ai-gateway": {
        # El proxy de LLM no mira roles: los cuatro mandan tenant y `X-Caller`.
        "academic": _permiso(),
        "classifier": _permiso(),
        "evaluation": _permiso(),
        "tutor": _permiso(),
    },
    "analytics": {},
    "classifier": {
        # Pide el `classifier_config_hash`, sin identidad.
        "academic": _permiso(),
        # `reclassify_all` se llama a sí mismo con su cuenta de servicio.
        "classifier": _permiso("classifier_worker"),
    },
    "content": {
        "academic": _permiso("academic_service"),
        "tutor": _permiso("tutor_service"),
    },
    "ctr": {
        # Barrido y reclasificación con su cuenta; la clasificación al cierre
        # reenvía la identidad de quien la pidió.
        "classifier": _permiso("classifier_worker", usuario=True),
        "tutor": _permiso("tutor_service"),
    },
    "evaluation": {
        # Declaración pendiente y entregas, con la identidad del alumno.
        "tutor": _permiso(usuario=True),
    },
    "execution": {
        # Los roles de quien pide la corrección más el rol interno del cupo.
        "evaluation": _permiso("correccion_ia", usuario=True),
    },
    "governance": {
        # Leen prompts, sin identidad.
        "academic": _permiso(),
        "evaluation": _permiso(),
        "tutor": _permiso(),
    },
    "integrity-attestation": {},
    "tutor": {
        # Reporta los resultados de una corrida con la identidad del alumno.
        "execution": _permiso(usuario=True),
    },
}


def nombre_de_variable(emisor: str) -> str:
    """Nombre de la variable de entorno del token de ``emisor``."""
    return f"INTERNAL_SERVICE_TOKEN_{emisor.upper()}"


class AjustesIdentidadServicios(BaseModel):
    """Campos de configuración compartidos. Va como primera base del ``Settings``
    de cada servicio: ``class Settings(AjustesIdentidadServicios, BaseSettings)``.

    El ``Settings`` del servicio declara además ``service_name``,
    ``environment``, ``gateway_shared_secret`` e ``internal_service_token``.
    """

    # Sin declarar (``None``) es automático: ver ``firma_exigida``. La variable
    # vacía o con el valor ``auto`` también es automático.
    require_gateway_signature: bool | None = None
    # ``true``: fuera de desarrollo el servicio no arranca sin
    # ``GATEWAY_SHARED_SECRET``. Default ``false``: arranca con un WARNING.
    gateway_signature_strict_startup: bool = False
    # ``true``: el token compartido ``INTERNAL_SERVICE_TOKEN`` deja de valer
    # como procedencia; solo entran los emisores con token propio.
    internal_token_solo_por_servicio: bool = False

    # Un token por servicio emisor. Un servicio necesita el suyo (para llamar)
    # y los de quienes lo llaman (para comprobarlos). Vacío => ese emisor sigue
    # con el token compartido.
    internal_service_token_academic: str = ""
    internal_service_token_classifier: str = ""
    internal_service_token_content: str = ""
    internal_service_token_evaluation: str = ""
    internal_service_token_execution: str = ""
    internal_service_token_tutor: str = ""

    @field_validator("require_gateway_signature", mode="before")
    @classmethod
    def _automatico(cls, v: Any) -> Any:
        if isinstance(v, str) and v.strip().lower() in ("", "auto"):
            return None
        return v

    @model_validator(mode="after")
    def _identidad_entre_servicios(self) -> Self:
        _revisar_al_arrancar(self)
        return self


def _receptor(ajustes: Any) -> str:
    """Nombre corto del servicio (``tutor-service`` -> ``tutor``)."""
    nombre = str(getattr(ajustes, "service_name", "") or "")
    return nombre.removesuffix("-service")


def _token_de(ajustes: Any, emisor: str) -> str:
    if emisor not in EMISORES:
        return ""
    return str(getattr(ajustes, f"internal_service_token_{emisor}", "") or "")


def tiene_token_interno(ajustes: Any) -> bool:
    """True si hay algún token interno cargado: el compartido o el de un emisor."""
    if getattr(ajustes, "internal_service_token", ""):
        return True
    return any(_token_de(ajustes, e) for e in EMISORES)


def firma_exigida(ajustes: Any) -> bool:
    """True si el servicio exige procedencia (firma del gateway o token interno).

    Con ``REQUIRE_GATEWAY_SIGNATURE`` declarada manda ella. Sin declarar, se
    exige cuando hay ``GATEWAY_SHARED_SECRET`` y el entorno no es de desarrollo:
    el stack local, los tests y el smoke siguen autenticando por headers X-*.
    """
    explicito = getattr(ajustes, "require_gateway_signature", None)
    if explicito is not None:
        return bool(explicito)
    secreto = getattr(ajustes, "gateway_shared_secret", "")
    return bool(secreto) and not es_desarrollo(str(getattr(ajustes, "environment", "")))


def headers_de_servicio(ajustes: Any, emisor: str) -> dict[str, str]:
    """Headers de procedencia para una llamada directa a otro servicio.

    Con el token propio de ``emisor`` configurado manda ese token y el nombre;
    si no, el token compartido como antes. Sin ninguno, ``{}``.
    """
    propio = _token_de(ajustes, emisor)
    if propio:
        return {SERVICE_TOKEN_HEADER: propio, SERVICE_NAME_HEADER: emisor}
    compartido = str(getattr(ajustes, "internal_service_token", "") or "")
    return {SERVICE_TOKEN_HEADER: compartido} if compartido else {}


@dataclass(frozen=True)
class TokenInterno:
    """Resultado de comprobar el token interno de un pedido.

    ``aceptado``: el pedido viene de un servicio. ``emisor`` dice cuál, o
    ``None`` si entró con el token compartido (no se sabe cuál). ``rechazo``:
    el token del emisor es válido pero el pedido declara algo que ese emisor no
    puede; corresponde un 403 con ese texto. Sin ``aceptado`` ni ``rechazo`` el
    token no prueba nada y la procedencia tiene que salir de la firma.
    """

    aceptado: bool = False
    emisor: str | None = None
    rechazo: str | None = None


_SIN_TOKEN = TokenInterno()


def _roles_declarados(roles: str | None) -> frozenset[str]:
    return frozenset(r.strip() for r in (roles or "").split(",") if r.strip())


def verificar_token_interno(
    ajustes: Any,
    *,
    token: str | None,
    emisor: str | None,
    roles: str | None,
) -> TokenInterno:
    """Comprueba ``X-Internal-Service-Token`` y, si se sabe el emisor, sus límites.

    - Pedido con nombre de emisor y token de ese emisor configurado acá: se
      compara contra ESE token (tiempo constante). El token de otro emisor o el
      compartido no sirven. Si coincide, se aplican los límites de
      ``EMISORES_ACEPTADOS`` para este servicio.
    - Pedido sin nombre, o de un emisor cuyo token no está configurado acá:
      vale el token compartido, salvo con ``INTERNAL_TOKEN_SOLO_POR_SERVICIO``.

    No lanza. Args: ``token`` es ``X-Internal-Service-Token``, ``emisor`` es
    ``X-Internal-Service-Name`` y ``roles`` es ``X-User-Roles`` tal cual llegó.
    """
    if not token or not isinstance(token, str):
        return _SIN_TOKEN
    nombre = emisor.strip().lower() if isinstance(emisor, str) else ""
    propio = _token_de(ajustes, nombre)
    if propio:
        if not valid_service_token(propio, token):
            return _SIN_TOKEN
        rechazo = _fuera_de_la_tabla(_receptor(ajustes), nombre, roles)
        return TokenInterno(rechazo=rechazo) if rechazo else TokenInterno(True, nombre)
    compartido = str(getattr(ajustes, "internal_service_token", "") or "")
    solo_por_servicio = bool(getattr(ajustes, "internal_token_solo_por_servicio", False))
    if not solo_por_servicio and valid_service_token(compartido, token):
        return TokenInterno(aceptado=True)
    return _SIN_TOKEN


def _fuera_de_la_tabla(receptor: str, emisor: str, roles: str | None) -> str | None:
    """Motivo del rechazo si ``emisor`` declara ante ``receptor`` algo que no puede."""
    permiso = EMISORES_ACEPTADOS.get(receptor, {}).get(emisor)
    if permiso is None:
        return f"El servicio '{emisor}' no puede llamar a este servicio"
    declarados = _roles_declarados(roles)
    internos_de_mas = (declarados & ROLES_INTERNOS) - permiso.roles_internos
    de_usuario = declarados - ROLES_INTERNOS
    if internos_de_mas or (de_usuario and not permiso.reenvia_usuario):
        return f"El servicio '{emisor}' no puede declarar esos roles ante este servicio"
    return None


@dataclass(frozen=True)
class Rechazo:
    """Por qué no entra un pedido: status HTTP y texto para el cliente."""

    status: int
    detalle: str


def comprobar_procedencia(
    ajustes: Any,
    *,
    user_id: str | None,
    tenant_id: str | None,
    roles: str | None,
    ts: str | None,
    signature: str | None,
    signature_v2: str | None = None,
    email: str | None = None,
    email_verified: str | None = None,
    token: str | None = None,
    emisor: str | None = None,
) -> Rechazo | None:
    """La comprobación de procedencia de un pedido, igual en todos los servicios.

    ``None`` si el pedido entra: no se exige firma, o trae un token interno
    válido dentro de lo que su emisor puede declarar, o trae la firma del
    gateway. Si no, el ``Rechazo``: 403 si un emisor identificado declara de
    más, 401 si no hay prueba de procedencia. Cada argumento es el header
    homónimo tal cual llegó.
    """
    if not firma_exigida(ajustes):
        return None
    interno = verificar_token_interno(ajustes, token=token, emisor=emisor, roles=roles)
    if interno.aceptado:
        return None
    if interno.rechazo:
        return Rechazo(403, interno.rechazo)
    ok = verify_gateway_signature(
        str(getattr(ajustes, "gateway_shared_secret", "") or ""),
        user_id or "",
        tenant_id or "",
        roles or "",
        ts,  # type: ignore[arg-type]  # verify maneja None y no numéricos
        signature or "",
        signature_v2=signature_v2,
        email=email or "",
        email_verified=email_verified,
        accept_legacy=bool(getattr(ajustes, "gateway_signature_accept_legacy", True)),
    )
    return None if ok else Rechazo(401, "Firma del gateway ausente o invalida")


def _revisar_al_arrancar(ajustes: Any) -> None:
    """Avisos de arranque, y el corte si se pidió arranque estricto.

    Corre al construir el ``Settings``. Fuera de desarrollo solamente. Los
    mensajes nombran variables, nunca valores.
    """
    entorno = str(getattr(ajustes, "environment", ""))
    if es_desarrollo(entorno):
        return
    servicio = str(getattr(ajustes, "service_name", "") or "servicio")
    receptor = _receptor(ajustes)
    emisores = sorted(EMISORES_ACEPTADOS.get(receptor, {}))
    secreto = bool(getattr(ajustes, "gateway_shared_secret", ""))
    compartido = bool(getattr(ajustes, "internal_service_token", ""))
    solo_por_servicio = bool(getattr(ajustes, "internal_token_solo_por_servicio", False))

    if not secreto:
        if getattr(ajustes, "gateway_signature_strict_startup", False):
            exigir_configuracion(
                servicio,
                entorno,
                [
                    "GATEWAY_SHARED_SECRET vacía con GATEWAY_SIGNATURE_STRICT_STARTUP=true: "
                    "cargar el mismo secreto que tiene el api-gateway."
                ],
            )
        logger.warning(
            "%s: GATEWAY_SHARED_SECRET sin configurar. El servicio NO puede comprobar la "
            "procedencia de los pedidos: acepta los headers de identidad de cualquiera que "
            "llegue a su puerto. Cargar el secreto del api-gateway.",
            servicio,
        )
    elif getattr(ajustes, "require_gateway_signature", None) is False:
        logger.warning(
            "%s: REQUIRE_GATEWAY_SIGNATURE=false declarada a mano. La firma del gateway no "
            "se exige aunque el secreto está cargado.",
            servicio,
        )

    if not firma_exigida(ajustes) or not emisores:
        return
    con_token_propio = [e for e in emisores if _token_de(ajustes, e)]
    if solo_por_servicio:
        faltan = [nombre_de_variable(e) for e in emisores if e not in con_token_propio]
        if faltan:
            logger.warning(
                "%s: INTERNAL_TOKEN_SOLO_POR_SERVICIO=true y faltan %s. Los pedidos directos "
                "de esos servicios se rechazan con 401.",
                servicio,
                ", ".join(faltan),
            )
    elif compartido:
        logger.warning(
            "%s: sigue activo el token compartido INTERNAL_SERVICE_TOKEN. Quien lo tenga "
            "puede declarar cualquier identidad y rol ante este servicio. Cargar los tokens "
            "por servicio y prender INTERNAL_TOKEN_SOLO_POR_SERVICIO.",
            servicio,
        )
    elif not con_token_propio:
        logger.warning(
            "%s: se exige la firma del gateway y no hay ningún token interno configurado. "
            "Los pedidos directos de otros servicios (%s) se rechazan con 401. Cargar "
            "INTERNAL_SERVICE_TOKEN o los tokens por servicio.",
            servicio,
            ", ".join(emisores),
        )
