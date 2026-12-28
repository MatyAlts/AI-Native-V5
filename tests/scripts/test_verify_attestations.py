"""Pruebas de scripts/verify-attestations.py con claves Ed25519 efimeras."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ctr_service.services.hashing import (
    compute_chain_hash,
    compute_self_hash,
    verify_chain_against_episode,
)
from integrity_attestation_service.services.signing import (
    compute_canonical_buffer,
    compute_signer_pubkey_id,
    load_private_key,
    sign_buffer,
)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify-attestations.py"


def _write_pub(key: Ed25519PrivateKey, path: Path) -> None:
    path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )


def _att(key: Ed25519PrivateKey, episode: str, chain: str = "a" * 64) -> dict:
    fields = {
        "episode_id": episode,
        "tenant_id": "t-1",
        "final_chain_hash": chain,
        "total_events": 3,
        "ts_episode_closed": "2026-01-01T00:00:00Z",
        "schema_version": "1.0.0",
    }
    sig = sign_buffer(key, compute_canonical_buffer(**fields))
    return {
        **fields,
        "signature": sig,
        "signer_pubkey_id": compute_signer_pubkey_id(key.public_key()),
        "ts_attested": "2026-01-01T00:00:01Z",
    }


def _journal(d: Path, atts: list[dict]) -> None:
    (d / "attestations-2026-01-01.jsonl").write_text(
        "\n".join(json.dumps(a) for a in atts) + "\n", encoding="utf-8"
    )


def _run(*args: str) -> int:
    return subprocess.run(  # noqa: S603 - argumentos fijos del test
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    ).returncode


def test_firma_legitima_sale_0(tmp_path: Path) -> None:
    k = Ed25519PrivateKey.generate()
    _write_pub(k, tmp_path / "k.pem")
    _journal(tmp_path, [_att(k, "e1")])
    assert _run("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem")) == 0


def test_firmante_desconocido_sale_1(tmp_path: Path) -> None:
    k, otra = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    _write_pub(k, tmp_path / "k.pem")
    _journal(tmp_path, [_att(otra, "e1")])
    assert _run("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem")) == 1


def test_llavero_con_ambas_claves_sale_0(tmp_path: Path) -> None:
    k1, k2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    _write_pub(k1, tmp_path / "k1.pem")
    _write_pub(k2, tmp_path / "k2.pem")
    _journal(tmp_path, [_att(k1, "e1"), _att(k2, "e2")])
    assert (
        _run(
            "--jsonl-dir",
            str(tmp_path),
            "--pubkey-pem",
            str(tmp_path / "k1.pem"),
            "--pubkey-pem",
            str(tmp_path / "k2.pem"),
        )
        == 0
    )


def test_duplicado_identico_sale_0(tmp_path: Path) -> None:
    k = Ed25519PrivateKey.generate()
    _write_pub(k, tmp_path / "k.pem")
    a = _att(k, "e1")
    _journal(tmp_path, [a, a])
    assert _run("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem")) == 0


def test_directorio_sin_journals_sale_2(tmp_path: Path) -> None:
    k = Ed25519PrivateKey.generate()
    _write_pub(k, tmp_path / "k.pem")
    d = tmp_path / "vacio"
    d.mkdir()
    pem = str(tmp_path / "k.pem")
    assert _run("--jsonl-dir", str(d), "--pubkey-pem", pem) == 2
    assert _run("--jsonl-dir", str(d), "--pubkey-pem", pem, "--permitir-vacio") == 0


# ── Duplicados, clave fijada y cruce con la base (ANV5-CTR-004) ────────

RAIZ = Path(__file__).resolve().parents[2]
TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
VIEJO = "2026-01-01T00:00:05Z"


def _modulo():
    spec = importlib.util.spec_from_file_location("verify_attestations_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _correr(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - argumentos fijos del test
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    )


def _firmar(key: Ed25519PrivateKey, episode: str, **cambios: object) -> dict:
    fields = {
        "episode_id": episode,
        "tenant_id": TENANT,
        "final_chain_hash": "a" * 64,
        "total_events": 3,
        "ts_episode_closed": "2026-01-01T00:00:00Z",
        "schema_version": "1.0.0",
        **cambios,
    }
    return {
        **fields,
        "signature": sign_buffer(key, compute_canonical_buffer(**fields)),
        "signer_pubkey_id": compute_signer_pubkey_id(key.public_key()),
        "ts_attested": "2026-01-01T00:00:01Z",
    }


def _cierre(att: dict, **cambios: object) -> dict:
    """Fila de la exportacion que corresponde a una attestation."""
    return {
        "episode_id": att["episode_id"],
        "tenant_id": att["tenant_id"],
        "estado": "closed",
        "total_events": att["total_events"],
        "final_chain_hash": att["final_chain_hash"],
        "ts_episode_closed": att["ts_episode_closed"],
        "closed_at": VIEJO,
        "cadena_completa": True,
        **cambios,
    }


def _escenario(tmp_path: Path, cierres: list[dict], nombre: str = "c.csv") -> list[str]:
    """Escribe la exportacion y devuelve los argumentos del cruce."""
    export = tmp_path / nombre
    _modulo().escribir_export(export, cierres, None)
    return [
        "--jsonl-dir",
        str(tmp_path),
        "--pubkey-pem",
        str(tmp_path / "k.pem"),
        "--cruce-export",
        str(export),
    ]


def _clave(tmp_path: Path) -> Ed25519PrivateKey:
    k = Ed25519PrivateKey.generate()
    _write_pub(k, tmp_path / "k.pem")
    return k


def test_duplicado_en_conflicto_sale_1(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    for cambio in (
        {"final_chain_hash": "b" * 64},
        {"total_events": 4},
        {"tenant_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"},
        {"ts_episode_closed": "2026-01-01T00:00:09Z"},
    ):
        _journal(tmp_path, [_firmar(k, "e1"), _firmar(k, "e1", **cambio)])
        r = _correr("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem"))
        assert r.returncode == 1, cambio
        assert "Duplicados en conflicto:         1" in r.stdout


def test_duplicado_identico_solo_advierte_salvo_estricto(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a = _firmar(k, "e1")
    _journal(tmp_path, [a, a])
    base = ("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem"))
    r = _correr(*base)
    assert r.returncode == 0
    assert "[WARN] Episodios con la misma attestation escrita mas de una vez: 1" in r.stdout
    assert _correr(*base, "--estricto").returncode == 1


def test_clave_de_ejemplo_solo_en_modo_desarrollo(tmp_path: Path) -> None:
    dev = RAIZ / "apps" / "integrity-attestation-service" / "dev-keys"
    k = load_private_key(dev / "dev-private.pem")
    _journal(tmp_path, [_firmar(k, "e1")])
    base = ("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(dev / "dev-public.pem"))
    assert _correr(*base).returncode == 2
    assert _correr(*base, "--modo-desarrollo").returncode == 0


def test_huella_fijada(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    _journal(tmp_path, [_firmar(k, "e1")])
    base = ("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem"))
    huella = _modulo().huella_sha256(k.public_key())
    assert huella.startswith(compute_signer_pubkey_id(k.public_key()))
    assert _correr(*base, "--huella-sha256", huella).returncode == 0
    assert _correr(*base, "--huella-sha256", "0" * 64).returncode == 2


def test_salida_en_ascii(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a, b = _firmar(k, "e1"), _firmar(k, "e2")
    _journal(tmp_path, [a, a, _firmar(k, "e1", total_events=9), b])
    r = _correr(*_escenario(tmp_path, [_cierre(b, final_chain_hash="c" * 64)]), "-v")
    assert r.returncode == 1
    assert (r.stdout + r.stderr).isascii()


def test_cruce_sano_sale_0_en_csv_y_en_json(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    atts = [_firmar(k, "e1"), _firmar(k, "e2", final_chain_hash="b" * 64, total_events=7)]
    _journal(tmp_path, atts)
    for nombre in ("c.csv", "c.json"):
        r = _correr(*_escenario(tmp_path, [_cierre(a) for a in atts], nombre))
        assert r.returncode == 0, r.stdout + r.stderr
        assert "Episodios cerrados en la base:   2" in r.stdout
        assert "RESULTADO: OK" in r.stdout


def test_cruce_detecta_cerrado_sin_attestation(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a, falta = _firmar(k, "e1"), _firmar(k, "e2")
    _journal(tmp_path, [a])
    args = _escenario(tmp_path, [_cierre(a), _cierre(falta)])
    r = _correr(*args)
    assert r.returncode == 1
    assert "Cerrados sin attestation:        1" in r.stdout
    # Fuera del periodo auditado no se exige attestation.
    assert _correr(*args, "--desde", "2026-02-01T00:00:00Z").returncode == 0


def test_cruce_tolera_los_cierres_recientes(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a, falta = _firmar(k, "e1"), _firmar(k, "e2")
    _journal(tmp_path, [a])
    hace_una_hora = (datetime.now(UTC) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    args = _escenario(tmp_path, [_cierre(a), _cierre(falta, closed_at=hace_una_hora)])
    r = _correr(*args)
    assert r.returncode == 0
    assert "Cierres recientes pendientes:    1" in r.stdout
    assert _correr(*args, "--tolerancia-horas", "0").returncode == 1


def test_cruce_detecta_hash_que_no_coincide(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a = _firmar(k, "e1")
    _journal(tmp_path, [a])
    r = _correr(*_escenario(tmp_path, [_cierre(a, final_chain_hash="b" * 64)]))
    assert r.returncode == 1
    assert "Attestations que no coinciden:   1" in r.stdout


def test_cruce_detecta_total_de_eventos_que_no_es_un_cierre(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a = _firmar(k, "e1")
    _journal(tmp_path, [a])
    r = _correr(*_escenario(tmp_path, [_cierre(a, total_events=5)]))
    assert r.returncode == 1
    assert "Attestations que no coinciden:   1" in r.stdout


def test_cruce_detecta_attestation_sin_episodio(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a, sobra = _firmar(k, "e1"), _firmar(k, "e2")
    _journal(tmp_path, [a, sobra])
    r = _correr(*_escenario(tmp_path, [_cierre(a)]))
    assert r.returncode == 1
    assert "Attestations sin episodio:       1" in r.stdout


def test_cruce_detecta_cadena_incompleta(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    a = _firmar(k, "e1")
    _journal(tmp_path, [a])
    r = _correr(*_escenario(tmp_path, [_cierre(a, cadena_completa=False)]))
    assert r.returncode == 1
    assert "Cadenas incompletas en la base:  1" in r.stdout


def test_firma_invalida_no_cuenta_como_attestation_del_episodio(tmp_path: Path) -> None:
    _clave(tmp_path)
    a = _firmar(Ed25519PrivateKey.generate(), "e1")
    _journal(tmp_path, [a])
    r = _correr(*_escenario(tmp_path, [_cierre(a)]))
    assert r.returncode == 1
    assert "Cerrados sin attestation:        1" in r.stdout


def test_exportacion_ilegible_sale_2(tmp_path: Path) -> None:
    k = _clave(tmp_path)
    _journal(tmp_path, [_firmar(k, "e1")])
    (tmp_path / "c.csv").write_text("episode_id,tenant_id\ne1,t\n", encoding="utf-8")
    base = ("--jsonl-dir", str(tmp_path), "--pubkey-pem", str(tmp_path / "k.pem"))
    assert _correr(*base, "--cruce-export", str(tmp_path / "c.csv")).returncode == 2
    assert _correr(*base, "--cruce-export", str(tmp_path / "no-existe.csv")).returncode == 2


def test_exportar_sin_base_sale_2(tmp_path: Path) -> None:
    assert _correr("--exportar-cierres", str(tmp_path / "c.csv")).returncode == 2
    r = _correr("--exportar-cierres", str(tmp_path / "c.csv"), "--ctr-db-url-env", "NO_EXISTE_X")
    assert r.returncode == 2


# ── armar_cierres: de filas de la base a la exportacion ────────────────

EPISODIO = "11111111-1111-1111-1111-111111111111"


def _cadena(tipos: list[str]) -> list[dict]:
    """Eventos encadenados como los persiste el ctr-service."""
    eventos: list[dict] = []
    prev = "0" * 64
    for seq, tipo in enumerate(tipos):
        ts = datetime(2026, 1, 1, 0, 0, seq, tzinfo=UTC)
        logico = {
            "event_uuid": f"22222222-2222-2222-2222-{seq:012d}",
            "episode_id": EPISODIO,
            "tenant_id": TENANT,
            "seq": seq,
            "event_type": tipo,
            "ts": ts.isoformat().replace("+00:00", "Z"),
            "payload": {"nota": "año"},
            "prompt_system_hash": "c" * 64,
            "prompt_system_version": "v1.0.0",
            "classifier_config_hash": "d" * 64,
        }
        self_hash = compute_self_hash(logico)
        chain = compute_chain_hash(self_hash, prev)
        eventos.append(
            {
                **logico,
                "ts": ts,
                # asyncpg entrega el JSONB como texto.
                "payload": json.dumps(logico["payload"]),
                "self_hash": self_hash,
                "chain_hash": chain,
                "prev_chain_hash": prev,
            }
        )
        prev = chain
    return eventos


def _episodio(eventos: list[dict], estado: str = "closed") -> dict:
    return {
        "id": EPISODIO,
        "tenant_id": TENANT,
        "estado": estado,
        "closed_at": datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC),
        "events_count": len(eventos),
        "last_chain_hash": eventos[-1]["chain_hash"],
    }


def test_armar_cierres_usa_el_evento_de_cierre_y_no_el_ultimo() -> None:
    # `reflexion_completada` llega despues del cierre: el hash firmado es el
    # del evento de cierre, no `last_chain_hash`.
    eventos = _cadena(
        ["episodio_abierto", "prompt_enviado", "episodio_cerrado", "reflexion_completada"]
    )
    filas = _modulo().armar_cierres(
        [_episodio(eventos)], {EPISODIO: eventos}, verify_chain_against_episode
    )
    assert filas == [
        {
            "episode_id": EPISODIO,
            "tenant_id": TENANT,
            "estado": "closed",
            "closed_at": "2026-01-01T00:00:30Z",
            "cadena_completa": True,
            "total_events": 3,
            "final_chain_hash": eventos[2]["chain_hash"],
            "ts_episode_closed": "2026-01-01T00:00:02Z",
        }
    ]


def test_armar_cierres_marca_la_cadena_alterada_o_con_hueco() -> None:
    mod = _modulo()
    eventos = _cadena(["episodio_abierto", "prompt_enviado", "episodio_cerrado"])
    alterados = [dict(e) for e in eventos]
    alterados[1]["payload"] = json.dumps({"nota": "otra"})
    (fila,) = mod.armar_cierres(
        [_episodio(alterados)], {EPISODIO: alterados}, verify_chain_against_episode
    )
    assert fila["cadena_completa"] is False

    con_hueco = [eventos[0], eventos[2]]
    (fila,) = mod.armar_cierres(
        [{**_episodio(eventos), "events_count": 3}],
        {EPISODIO: con_hueco},
        verify_chain_against_episode,
    )
    assert fila["cadena_completa"] is False


def test_armar_cierres_informa_un_cerrado_sin_evento_de_cierre(tmp_path: Path) -> None:
    mod = _modulo()
    eventos = _cadena(["episodio_abierto", "prompt_enviado"])
    filas = mod.armar_cierres(
        [_episodio(eventos)], {EPISODIO: eventos}, verify_chain_against_episode
    )
    assert filas[0]["total_events"] == ""
    # Ida y vuelta por CSV y cruce: se informa como falla.
    mod.escribir_export(tmp_path / "c.csv", filas, None)
    leidas = mod.leer_export(tmp_path / "c.csv")
    r = mod.cruzar(
        [], leidas, ahora=datetime.now(UTC), tolerancia=timedelta(hours=24), desde=None, hasta=None
    )
    assert len(r["sin_evento_de_cierre"]) == 1


def test_exportacion_y_cruce_de_punta_a_punta(tmp_path: Path) -> None:
    mod = _modulo()
    k = _clave(tmp_path)
    eventos = _cadena(["episodio_abierto", "episodio_cerrado", "reflexion_completada"])
    filas = mod.armar_cierres(
        [_episodio(eventos)], {EPISODIO: eventos}, verify_chain_against_episode
    )
    att = _firmar(
        k,
        EPISODIO,
        final_chain_hash=eventos[1]["chain_hash"],
        total_events=2,
        ts_episode_closed="2026-01-01T00:00:01Z",
    )
    _journal(tmp_path, [att])
    r = _correr(*_escenario(tmp_path, filas))
    assert r.returncode == 0, r.stdout + r.stderr
