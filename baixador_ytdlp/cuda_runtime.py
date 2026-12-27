"""Baixa as DLLs CUDA só nas máquinas com placa NVIDIA, na primeira transcrição.

Elas somam 1,5 GB em disco e só servem para quem tem GPU NVIDIA; por isso ficam fora do
instalador. Vêm dos wheels oficiais da NVIDIA no PyPI: de cada um o app pede apenas o
intervalo de bytes das DLLs usadas e confere o SHA-256 fixado em ``cuda_manifest.py``.

Tudo aqui roda no processo auxiliar da transcrição, nunca na interface. Qualquer falha vira
exceção, e quem chama segue na CPU.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import shutil
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable
from pathlib import Path

from .config import DATA_DIR
from .cuda_manifest import FILES, PACKAGES, CudaFile

CUDA_DIR = DATA_DIR / "cuda"
DOWNLOAD_MB = round(sum(item.packed for item in FILES) / 1_000_000)
_CHUNK = 1024 * 1024
_ATTEMPTS = 4
_MIN_DRIVER = 12000            # cuDriverGetVersion(): CUDA 12.0, o mínimo das DLLs 12.x
_SPARE_DISK = 200_000_000

StatusCB = Callable[[str], None]
ProgressCB = Callable[[int], None]


def install_root() -> Path:
    """Pasta da versão fixada. Fica no perfil: atualizar o app não baixa tudo de novo."""
    return CUDA_DIR / "_".join(package.split("==")[1] for package in PACKAGES)


def nvidia_gpu_ready() -> bool:
    """Há placa NVIDIA com driver novo o bastante para as DLLs CUDA 12?"""
    try:
        driver = ctypes.WinDLL("nvcuda.dll")  # type: ignore[attr-defined, unused-ignore]
        version, count = ctypes.c_int(), ctypes.c_int()
        return (driver.cuInit(0) == 0
                and driver.cuDriverGetVersion(ctypes.byref(version)) == 0
                and driver.cuDeviceGetCount(ctypes.byref(count)) == 0
                and version.value >= _MIN_DRIVER and count.value > 0)
    except (AttributeError, OSError):
        return False


def _read_stamp(root: Path) -> dict:
    try:
        loaded = json.loads((root / "verificado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _write_stamp(root: Path, stamp: dict) -> None:
    temporary = root / "verificado.json.new"
    temporary.write_text(json.dumps(stamp), encoding="utf-8")
    temporary.replace(root / "verificado.json")


def _stat_key(path: Path) -> list[int]:
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def _sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def discard_changed_files() -> None:
    """Apaga DLL baixada que não confere mais; o próximo ``install`` a repõe.

    O hash só é refeito quando tamanho ou data mudaram desde a última conferência.
    """
    root = install_root()
    stamp = _read_stamp(root)
    changed = False
    for item in FILES:
        path = root / item.path
        if not path.is_file() or stamp.get(item.path) == _stat_key(path):
            continue
        changed = True
        if _sha256(path) == item.sha256:
            stamp[item.path] = _stat_key(path)
        else:
            stamp.pop(item.path, None)
            path.unlink()
    if changed:
        _write_stamp(root, stamp)


def _fetch(item: CudaFile, part: Path, received: Callable[[int], None],
           check: Callable[[], None]) -> None:
    """Traz os bytes compactados da DLL, continuando de onde o ``.part`` parou."""
    from .tools import USER_AGENT, _verified_ssl_context, require_https

    for attempt in range(1, _ATTEMPTS + 1):
        have = part.stat().st_size if part.exists() else 0
        if have > item.packed:
            part.unlink()
            have = 0
        received(have)
        if have == item.packed:
            return
        first, last = item.offset + have, item.offset + item.packed - 1
        request = urllib.request.Request(require_https(item.url), headers={  # noqa: S310
            "User-Agent": USER_AGENT, "Range": f"bytes={first}-{last}"})
        try:
            with urllib.request.urlopen(  # noqa: S310
                    request, timeout=30, context=_verified_ssl_context()) as response:
                if response.status != 206:
                    raise RuntimeError("o servidor ou a rede não aceitou baixar o arquivo por partes")
                with open(part, "ab") as handle:
                    while have < item.packed:
                        check()
                        chunk = response.read(min(_CHUNK, item.packed - have))
                        if not chunk:
                            break
                        handle.write(chunk)
                        have += len(chunk)
                        received(have)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == _ATTEMPTS:
                raise
        except OSError:                       # queda de rede, timeout, conexão fechada
            if attempt == _ATTEMPTS:
                raise
        if have == item.packed:
            return
        for _ in range(attempt * 10):
            check()
            time.sleep(0.1)
    raise RuntimeError("a conexão caiu antes do fim do download")


def _unpack(item: CudaFile, part: Path, target: Path, check: Callable[[], None]) -> None:
    """Descompacta e só coloca a DLL no lugar se o SHA-256 conferir."""
    from .tools import IntegrityError

    staged = target.with_suffix(".new")
    digest, inflater = hashlib.sha256(), zlib.decompressobj(-zlib.MAX_WBITS)
    written = 0
    try:
        with open(part, "rb") as source, open(staged, "wb") as handle:
            pending = b""
            while written <= item.size:
                check()
                pending = pending or source.read(_CHUNK)
                data = inflater.decompress(pending, _CHUNK * 4)
                if not data and not pending:
                    break
                pending = inflater.unconsumed_tail
                digest.update(data)
                handle.write(data)
                written += len(data)
    except zlib.error:
        written = -1
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    if written != item.size or digest.hexdigest() != item.sha256:
        staged.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
        raise IntegrityError(f"{target.name}: SHA-256 não confere. Download descartado.")
    staged.replace(target)
    part.unlink(missing_ok=True)


def _remove_old_versions() -> None:
    for folder in CUDA_DIR.iterdir():
        if folder.is_dir() and folder != install_root():
            shutil.rmtree(folder, ignore_errors=True)


def install(status: StatusCB, progress: ProgressCB, check: Callable[[], None],
            progress_range: tuple[int, int] = (0, 5)) -> None:
    """Baixa o que falta. ``check`` pausa ou levanta a exceção de cancelamento.

    Cancelar ou perder a rede guarda o que já veio; a próxima tentativa continua dali.
    """
    from filelock import FileLock, Timeout

    CUDA_DIR.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(CUDA_DIR / "instalando.lock"))
    waiting = False
    while True:                               # Cortes e Legendar podem pedir ao mesmo tempo
        check()
        try:
            lock.acquire(timeout=0.5)
            break
        except Timeout:
            if not waiting:
                waiting = True
                status("Aguardando o download da aceleração NVIDIA que já está em andamento…")
    try:
        _install_locked(status, progress, check, progress_range)
    finally:
        lock.release()


def _install_locked(status: StatusCB, progress: ProgressCB, check: Callable[[], None],
                    progress_range: tuple[int, int]) -> None:
    root = install_root()
    root.mkdir(parents=True, exist_ok=True)
    discard_changed_files()
    missing = [item for item in FILES if not (root / item.path).is_file()]
    if not missing:
        return
    needed = (sum(item.size for item in missing) + max(item.packed for item in missing)
              + _SPARE_DISK)
    if shutil.disk_usage(root).free < needed:
        raise RuntimeError(f"faltam {needed / 1e9:.1f} GB livres em disco")

    total = sum(item.packed for item in missing)
    low, high = progress_range
    status(f"Baixando a aceleração para placa NVIDIA ({total / 1e6:.0f} MB, só na primeira vez)…")
    finished, reported = 0, 0

    def received(partial: int) -> None:
        nonlocal reported
        done = finished + partial
        progress(low + round((high - low) * done / total))
        step = done * 20 // total             # um aviso a cada 5%: o texto vai para o registro
        if step > reported:
            reported = step
            status(f"Baixando a aceleração para placa NVIDIA: {done / 1e6:.0f} de "
                   f"{total / 1e6:.0f} MB")

    stamp = _read_stamp(root)
    for item in missing:
        target = root / item.path
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        _fetch(item, part, received, check)
        _unpack(item, part, target, check)
        stamp[item.path] = _stat_key(target)
        _write_stamp(root, stamp)
        finished += item.packed
    _remove_old_versions()
    status("Aceleração para placa NVIDIA instalada.")
