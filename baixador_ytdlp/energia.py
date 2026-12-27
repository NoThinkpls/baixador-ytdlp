"""Impede que o computador durma sozinho enquanto há uma tarefa rodando.

Só a suspensão por inatividade é segurada: a tela pode apagar, e fechar a tampa ou escolher
"Suspender" continuam valendo. O pedido pertence ao processo do app, então ele some junto se o
aplicativo cair. Falhar aqui nunca atrapalha a tarefa.
"""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess

from .plataforma import LINUX, MACOS, WINDOWS, sistema
from .processes import popen_isolated, terminate_process_tree

log = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set_execution_state(flags: int) -> int:  # pragma: no cover - somente Windows
    function = ctypes.windll.kernel32.SetThreadExecutionState
    function.argtypes = [ctypes.c_uint32]
    function.restype = ctypes.c_uint32
    return int(function(flags))


def inhibitor_command(platform_name: str, pid: int) -> list[str]:
    """Programa do sistema que segura a suspensão até ``pid`` terminar; vazio se não houver."""
    if platform_name == MACOS:
        return ["/usr/bin/caffeinate", "-i", "-w", str(pid)]
    if platform_name == LINUX:
        inhibit, tail = shutil.which("systemd-inhibit"), shutil.which("tail")
        if inhibit and tail:
            return [inhibit, "--what=sleep:idle", "--who=baixador-ytdlp",
                    "--why=Tarefa em andamento", "--mode=block",
                    tail, f"--pid={pid}", "-f", "/dev/null"]
    return []


class KeepAwake:
    """Liga e desliga o pedido. Use sempre na mesma thread: no Windows ele é por thread."""

    def __init__(self) -> None:
        self._platform = sistema()
        self._active = False
        self._process: subprocess.Popen | None = None

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, wanted: bool) -> None:
        if wanted == self._active:
            return
        self._active = wanted
        try:
            self._acquire() if wanted else self._release()
        except (OSError, AttributeError) as exc:
            log.warning("Controle de suspensão indisponível: %s", exc)

    def _acquire(self) -> None:
        if self._platform == WINDOWS:
            if not _set_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED):
                log.warning("O Windows recusou o pedido para não suspender.")
            return
        command = inhibitor_command(self._platform, os.getpid())
        if command:
            self._process = popen_isolated(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)

    def _release(self) -> None:
        if self._platform == WINDOWS:
            _set_execution_state(ES_CONTINUOUS)
            return
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        # O systemd-inhibit não repassa o sinal ao filho: encerra o grupo todo.
        terminate_process_tree(process, force=False)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
