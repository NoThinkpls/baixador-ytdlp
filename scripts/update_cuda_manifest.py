"""Regenera ``baixador_ytdlp/cuda_manifest.py`` a partir dos wheels oficiais da NVIDIA no PyPI.

O app baixa de cada wheel só as DLLs que o CTranslate2 usa, pelo intervalo de bytes. Este
script baixa os wheels inteiros, confere o SHA-256 publicado pelo PyPI e grava, para cada DLL,
onde ela está no arquivo e o SHA-256 dela já descompactada.

Uso: altere ``PACKAGES`` abaixo (sempre junto com o ctranslate2, ver CONTRIBUTING.md) e rode
``python scripts/update_cuda_manifest.py`` (baixa cerca de 1,3 GB).
"""
from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import urllib.request
import zipfile
from pathlib import Path

PACKAGES = (
    ("nvidia-cuda-runtime-cu12", "12.8.90"),
    ("nvidia-cublas-cu12", "12.8.4.1"),
    ("nvidia-cudnn-cu12", "9.10.2.21"),
)
# Ficam de fora: cudnn_adv64 (atenção e RNN, 282 MB) e nvblas64, que o CTranslate2 não chama.
SKIPPED_PREFIXES = ("cudnn_adv64_", "nvblas64_")
TARGET = Path(__file__).resolve().parents[1] / "baixador_ytdlp" / "cuda_manifest.py"

HEADER = '''"""DLLs CUDA que o app baixa sob demanda. Gerado por scripts/update_cuda_manifest.py; não edite."""
from __future__ import annotations

from typing import NamedTuple


class CudaFile(NamedTuple):
    path: str        # caminho dentro do wheel e da pasta de instalação
    url: str         # wheel oficial da NVIDIA no PyPI
    offset: int      # início dos dados compactados (deflate) dentro do wheel
    packed: int      # bytes compactados, o que é baixado
    size: int        # bytes depois de descompactar
    sha256: str      # hash da DLL descompactada


'''


def _download(url: str, sha256: str, folder: Path) -> Path:
    target = folder / url.rsplit("/", 1)[1]
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as response, open(target, "wb") as handle:  # noqa: S310
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            handle.write(chunk)
    if digest.hexdigest() != sha256:
        raise SystemExit(f"SHA-256 não confere: {url}")
    return target


def _entries(wheel: Path, url: str) -> list[tuple]:
    result = []
    with zipfile.ZipFile(wheel) as archive, open(wheel, "rb") as raw:
        for info in archive.infolist():
            name = info.filename.rsplit("/", 1)[-1]
            if not name.endswith(".dll") or name.startswith(SKIPPED_PREFIXES):
                continue
            if info.compress_type != zipfile.ZIP_DEFLATED:
                raise SystemExit(f"Compactação inesperada em {info.filename}")
            raw.seek(info.header_offset)
            name_size, extra_size = struct.unpack("<HH", raw.read(30)[26:30])
            digest = hashlib.sha256()
            with archive.open(info) as source:
                while chunk := source.read(1 << 20):
                    digest.update(chunk)
            result.append((info.filename, url, info.header_offset + 30 + name_size + extra_size,
                           info.compress_size, info.file_size, digest.hexdigest()))
    return result


def main() -> None:
    entries: list[tuple] = []
    with tempfile.TemporaryDirectory() as temporary:
        for package, version in PACKAGES:
            with urllib.request.urlopen(  # noqa: S310
                    f"https://pypi.org/pypi/{package}/{version}/json", timeout=60) as response:
                files = json.load(response)["urls"]
            wheel = next(item for item in files if item["filename"].endswith("win_amd64.whl"))
            path = _download(wheel["url"], wheel["digests"]["sha256"], Path(temporary))
            entries += _entries(path, wheel["url"])
            path.unlink()
    lines = [HEADER, "PACKAGES = (\n"]
    lines += [f'    "{package}=={version}",\n' for package, version in PACKAGES]
    lines += [")\n\nFILES = (\n"]
    for name, url, offset, packed, size, sha256 in entries:
        lines.append(f'    CudaFile(\n        "{name}",\n        "{url}",  # noqa: E501\n'
                     f'        {offset}, {packed}, {size},\n        "{sha256}",\n    ),\n')
    lines.append(")\n")
    TARGET.write_text("".join(lines), encoding="utf-8", newline="\n")
    print(f"{TARGET.name}: {len(entries)} DLLs, {sum(e[3] for e in entries) / 1e6:.0f} MB para baixar, "
          f"{sum(e[4] for e in entries) / 1e6:.0f} MB em disco")


if __name__ == "__main__":
    main()
