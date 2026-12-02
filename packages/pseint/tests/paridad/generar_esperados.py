"""Genera `esperados.json` corriendo cada caso con PSeInt oficial (HU-030, C11).

El árbitro de la paridad es PSeInt oficial, no nuestro intérprete: este script
se corre a mano, una vez, cuando se agregan o cambian casos, y el resultado se
commitea. Las pruebas de `paridad.test.ts` solo leen `esperados.json`.

Uso:
    python3 generar_esperados.py RUTA/AL/BINARIO/pseint
    python3 generar_esperados.py RUTA/AL/BINARIO/pseint --perfil plataforma

Sin `--perfil` (o con `--perfil oficial`) corre `casos/` con el perfil por
defecto y escribe `esperados.json`. Con `--perfil plataforma` (HU-059 +
HU-061) corre `../paridad-plataforma/casos/` con las dos opciones del perfil de
la plataforma prendidas por línea de comandos y escribe
`../paridad-plataforma/esperados.json`:
- `--force_define_vars=1`: usar una variable sin `Definir` es error (ERROR
  208/210/211 de ejecución, en la línea donde se usa).
- `--overload_equal=1`: `=` también asigna (`x = 5` igual que `x <- 5`); en
  una expresión sigue comparando.
El resto del perfil queda en sus valores por defecto. PSeInt acepta cualquier
opción de perfil como `--<opcion>=0|1` (ver `pseint --help`).

Versión usada para generar el archivo commiteado: PSeInt 20250314, Linux 64
bits (`pseint-l64-20250314.tgz` de SourceForge), perfil por defecto (sin
`--profile`).

Reglas de traducción de la salida de PSeInt:
- Se corre con `--nouser --fortest --rawerrors`: sin mensajes de estado y con
  los errores en formato fijo (`=== Line N: SynError C` / `ExeError C`).
- PSeInt lee los `.psc` en latin-1 y escribe en latin-1: se convierte ida y
  vuelta, así que los casos y el JSON quedan en UTF-8.
- Cada `Leer` escribe el indicador `> ` antes de esperar el dato. Es eco de la
  consola, no salida del algoritmo, y se quita (igual que el preludio de Python
  quita el texto de `input()`): se borra todo `> ` repetido al principio de una
  línea. Ningún caso escribe `> ` por su cuenta al principio de una línea.
- Un error de sintaxis no ejecuta nada: `tipo = "error_sintaxis"`, `linea` es la
  del primer error y `salida` queda vacía.
- Un error de ejecución corta el algoritmo: `tipo = "error_ejecucion"`, `linea`
  es la del error y `salida` es lo escrito antes.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CASOS = AQUI / "casos"
SALIDA = AQUI / "esperados.json"
PLATAFORMA = AQUI.parent / "paridad-plataforma"

# perfil -> (opciones extra de PSeInt, carpeta de casos, archivo de esperados)
PERFILES: dict[str, tuple[list[str], Path, Path]] = {
    "oficial": ([], CASOS, SALIDA),
    "plataforma": (
        ["--force_define_vars=1", "--overload_equal=1"],
        PLATAFORMA / "casos",
        PLATAFORMA / "esperados.json",
    ),
}

ERROR = re.compile(r"^=== Line (\d+): (SynError|ExeError) (\d+)\s*$")
INDICADOR_LEER = re.compile(r"(?m)^(?:> )+")


def correr(binario: str, caso: Path, opciones: list[str] | None = None) -> dict[str, object]:
    entrada_path = caso.with_suffix(".entrada")
    entrada = entrada_path.read_text(encoding="utf-8") if entrada_path.exists() else ""
    with tempfile.TemporaryDirectory() as tmp:
        fuente = Path(tmp) / "caso.psc"
        fuente.write_bytes(caso.read_text(encoding="utf-8").encode("latin-1"))
        proc = subprocess.run(  # noqa: S603 - binario que elige quien regenera, a mano
            [binario, str(fuente), "--nouser", "--fortest", "--rawerrors", *(opciones or [])],
            input=entrada.encode("latin-1"),
            capture_output=True,
            timeout=20,
            check=False,
        )
    texto = INDICADOR_LEER.sub("", proc.stdout.decode("latin-1"))
    lineas = texto.splitlines(keepends=True)
    for i, linea in enumerate(lineas):
        m = ERROR.match(linea)
        if m:
            sintaxis = m.group(2) == "SynError"
            previa = "" if sintaxis else "".join(lineas[:i])
            return {
                "tipo": "error_sintaxis" if sintaxis else "error_ejecucion",
                "linea": int(m.group(1)),
                "codigo_pseint": int(m.group(3)),
                "salida": previa,
            }
    return {"tipo": "ok", "linea": None, "codigo_pseint": None, "salida": texto}


def main() -> None:
    binario = sys.argv[1]
    perfil = sys.argv[sys.argv.index("--perfil") + 1] if "--perfil" in sys.argv else "oficial"
    opciones, casos, salida = PERFILES[perfil]
    esperados = {caso.stem: correr(binario, caso, opciones) for caso in sorted(casos.glob("*.psc"))}
    salida.write_text(json.dumps(esperados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(esperados)} casos ({perfil}) -> {salida}")


if __name__ == "__main__":
    main()
