#!/usr/bin/env python3
"""Corre gitleaks sobre todos los commits que trae un PR o un push.

Baja el binario de la release oficial con version y sha256 fijos. Lee del
entorno EVENTO, BASE_REF (PR), BEFORE (push) y RAMA. Solo stdlib y salida ASCII.
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

VERSION = "8.24.3"
# De gitleaks_8.24.3_checksums.txt, publicado en la release oficial.
SHA256 = "9991e0b2903da4c8f6122b5c3186448b927a5da4deef1fe45271c3793f4ee29c"
URL = (
    "https://github.com/gitleaks/gitleaks/releases/download/"
    f"v{VERSION}/gitleaks_{VERSION}_linux_x64.tar.gz"
)


def _existe(repo: Path, commit: str) -> bool:
    r = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=repo, capture_output=True
    )
    return r.returncode == 0


def rango(repo: Path, evento: str, base_ref: str, before: str, rama: str) -> str:
    """Rango de `git log` a escanear. Ante la duda escanea de mas, nunca de menos."""
    if evento == "pull_request":
        return f"origin/{base_ref}..HEAD"
    if before.strip("0") and _existe(repo, before):
        return f"{before}..HEAD"
    # Rama nueva (before en ceros) o force push (before ya no esta).
    if rama != "main":
        return "origin/main..HEAD"
    return "HEAD"


def verificar(datos: bytes, esperado: str = SHA256) -> None:
    real = hashlib.sha256(datos).hexdigest()
    if real != esperado:
        raise ValueError(f"sha256 de gitleaks no coincide: {real}")


def _bajar(destino: Path) -> Path:
    with urllib.request.urlopen(URL, timeout=60) as resp:
        datos = resp.read()
    verificar(datos)
    with tarfile.open(fileobj=io.BytesIO(datos), mode="r:gz") as tar:
        contenido = tar.extractfile("gitleaks").read()
    binario = destino / "gitleaks"
    binario.write_bytes(contenido)
    binario.chmod(0o755)
    return binario


def main() -> int:
    repo = Path.cwd()
    commits = rango(
        repo,
        os.environ["EVENTO"],
        os.environ.get("BASE_REF", ""),
        os.environ.get("BEFORE", ""),
        os.environ.get("RAMA", ""),
    )
    # check=True: un rango que git no entiende frena en vez de escanear nada.
    total = subprocess.run(
        ["git", "rev-list", "--count", commits], check=True, capture_output=True, text=True
    ).stdout.strip()
    print(f"gitleaks {VERSION}: {commits} ({total} commits)", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        binario = _bajar(Path(tmp))
        return subprocess.run(
            [str(binario), "git", "--redact", "-v", f"--log-opts={commits}", "."]
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
