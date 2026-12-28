"""Pruebas de scripts/reconciliar-attestations.py (cruce puro, sin base)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reconciliar-attestations.py"
_spec = importlib.util.spec_from_file_location("reconciliar_attestations", SCRIPT)
assert _spec is not None and _spec.loader is not None
rec = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rec
_spec.loader.exec_module(rec)

AHORA = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
SLO = timedelta(hours=24)


def _ep(episode_id: str, horas_cerrado: float, seq_perdidos: int = 0) -> dict:
    return {
        "episode_id": episode_id,
        "tenant_id": "t-1",
        "closed_at": AHORA - timedelta(hours=horas_cerrado),
        "events_count": 5,
        "seq_perdidos": seq_perdidos,
        "integrity_compromised": seq_perdidos > 0,
    }


def test_journal_junta_los_episodios_de_todos_los_archivos(tmp_path: Path) -> None:
    (tmp_path / "attestations-2026-12-26.jsonl").write_text(
        json.dumps({"episode_id": "AAA"}) + "\n\n" + "esto no es json\n", encoding="utf-8"
    )
    (tmp_path / "attestations-2026-12-27.jsonl").write_text(
        json.dumps({"episode_id": "bbb"}) + "\n" + json.dumps({"otra": 1}) + "\n", encoding="utf-8"
    )
    (tmp_path / "otro.jsonl").write_text(json.dumps({"episode_id": "ccc"}) + "\n", encoding="utf-8")

    ids, archivos, ilegibles = rec.episodios_del_journal(tmp_path)

    assert ids == {"aaa", "bbb"}
    assert archivos == 2
    assert ilegibles == 2


def test_un_episodio_con_attestation_no_se_lista() -> None:
    assert rec.clasificar([_ep("aaa", 48)], {"aaa"}, ahora=AHORA, slo=SLO) == []


def test_cerrado_fuera_del_slo_y_sin_attestation_es_faltante() -> None:
    (s,) = rec.clasificar([_ep("aaa", 48)], set(), ahora=AHORA, slo=SLO)
    assert s.categoria == rec.FALTANTE
    assert s.episode_id == "aaa"


def test_cerrado_reciente_queda_dentro_del_slo() -> None:
    (s,) = rec.clasificar([_ep("aaa", 2)], set(), ahora=AHORA, slo=SLO)
    assert s.categoria == rec.DENTRO_DEL_SLO


def test_episodio_con_huecos_no_cuenta_como_faltante() -> None:
    """ANV5-CTR-006: se cierra sin pedir attestation, y eso es lo esperado."""
    (s,) = rec.clasificar([_ep("aaa", 48, seq_perdidos=2)], set(), ahora=AHORA, slo=SLO)
    assert s.categoria == rec.CON_HUECOS
    assert s.seq_perdidos == 2


def test_sin_fecha_de_cierre_es_faltante() -> None:
    ep = {**_ep("aaa", 1), "closed_at": None}
    (s,) = rec.clasificar([ep], set(), ahora=AHORA, slo=SLO)
    assert s.categoria == rec.FALTANTE
    assert s.closed_at is None


def test_el_script_no_tiene_sentencias_de_escritura() -> None:
    fuente = SCRIPT.read_text(encoding="utf-8").upper()
    for palabra in ("INSERT ", "UPDATE ", "DELETE ", "XADD", "TRUNCATE"):
        assert palabra not in fuente, f"el script es de solo lectura: aparece {palabra!r}"
    assert "SET TRANSACTION READ ONLY" in fuente


def test_sin_url_de_base_sale_con_2(tmp_path: Path) -> None:
    resultado = subprocess.run(  # noqa: S603 - argumentos fijos del test
        [sys.executable, str(SCRIPT), "--jsonl-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert resultado.returncode == 2
    assert "CTR_STORE_URL" in resultado.stderr
