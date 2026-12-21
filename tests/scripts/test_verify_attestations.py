"""Pruebas de scripts/verify-attestations.py con claves Ed25519 efimeras."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from integrity_attestation_service.services.signing import (
    compute_canonical_buffer,
    compute_signer_pubkey_id,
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
