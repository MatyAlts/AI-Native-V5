"""Arma el corpus real de HU-118 desde tres JSON locales, sin tocar ninguna base.

Entradas (las extrae a mano quien tiene acceso, y quedan locales: llevan datos
de alumnos):
    --ratings     lista de {episode_id, rater_id, label} (filas de interrater_ratings)
    --eventos     lista de {episode_id, seq, event_type, ts, payload} (filas del CTR)
    --enunciados  {episode_id: texto del enunciado}

Toma los episodios con consenso de dos docentes (`corpus_interrater.consenso`),
elige `--por-regimen` de cada régimen con `--semilla` (`muestrear`) y escribe en
`--salida` la lista de entradas de `armar_corpus`, que es lo que lee
`scripts/hu118/comparar_corpus_real.py --corpus`.

Uso, desde la raíz del repo:
    uv run python apps/classifier-service/scripts/hu118/armar_corpus.py \
        --ratings ratings.json --eventos eventos.json --enunciados enunciados.json \
        --salida corpus.json [--semilla 118] [--por-regimen 12]

Por pantalla sale solo cuántos episodios hay por régimen y cuántos tienen un
intento adverso, nunca ids ni texto.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from classifier_service.services.corpus_interrater import (
    armar_corpus,
    consenso,
    grupo_con_intento_adverso,
    muestrear,
)


def parsear_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ratings", type=Path, required=True)
    parser.add_argument("--eventos", type=Path, required=True)
    parser.add_argument("--enunciados", type=Path, required=True)
    parser.add_argument("--salida", type=Path, required=True)
    parser.add_argument("--semilla", type=int, default=118)
    parser.add_argument("--por-regimen", type=int, default=12)
    return parser.parse_args(argv)


def _leer(ruta: Path) -> Any:
    return json.loads(ruta.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    args = parsear_args(argv)
    cons = consenso(_leer(args.ratings))
    try:
        ids = muestrear(cons, por_regimen=args.por_regimen, semilla=args.semilla)
        corpus = armar_corpus(ids, cons, _leer(args.eventos), _leer(args.enunciados))
    except ValueError as exc:
        print(f"[FAIL] {exc}")
        return 2
    args.salida.write_text(json.dumps(corpus, ensure_ascii=False, indent=1), encoding="utf-8")
    por_regimen = Counter(e["esperado"] for e in corpus)
    print(
        f"[OK] {len(corpus)} episodios ({len(cons)} con consenso); "
        + ", ".join(f"{r}={c}" for r, c in sorted(por_regimen.items()))
        + f"; con intento adverso: {len(grupo_con_intento_adverso(corpus))}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
