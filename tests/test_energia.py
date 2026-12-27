"""O computador não pode dormir no meio de uma tarefa, nem ficar acordado sem motivo."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from baixador_ytdlp import energia
from baixador_ytdlp.config import Settings
from baixador_ytdlp.ui.main_window import MainWindow
from baixador_ytdlp.ui.queue_page import QueuePage
from baixador_ytdlp.ui.transcription_page import TranscriptionPage

ROOT = Path(__file__).resolve().parents[1]


class KeepAwakeTests(unittest.TestCase):
    def test_windows_pede_uma_vez_e_devolve(self) -> None:
        with patch.object(energia, "sistema", return_value=energia.WINDOWS), \
                patch.object(energia, "_set_execution_state", return_value=1) as state:
            keeper = energia.KeepAwake()
            for wanted in (False, True, True, False):
                keeper.set_active(wanted)
        self.assertEqual([call.args[0] for call in state.call_args_list],
                         [energia.ES_CONTINUOUS | energia.ES_SYSTEM_REQUIRED, energia.ES_CONTINUOUS])

    def test_comandos_acompanham_o_processo_do_app(self) -> None:
        self.assertEqual(energia.inhibitor_command(energia.MACOS, 42)[-2:], ["-w", "42"])
        with patch.object(energia.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"):
            self.assertIn("--pid=42", energia.inhibitor_command(energia.LINUX, 42))
        with patch.object(energia.shutil, "which", return_value=None):
            self.assertEqual(energia.inhibitor_command(energia.LINUX, 42), [])

    @unittest.skipIf(sys.platform == "win32", "grupos de processo POSIX")
    def test_soltar_encerra_o_processo_auxiliar(self) -> None:
        with patch.object(energia, "sistema", return_value=energia.LINUX), \
                patch.object(energia, "inhibitor_command", return_value=["sleep", "60"]):
            keeper = energia.KeepAwake()
            keeper.set_active(True)
            process = keeper._process
            self.assertIsNone(process.poll())
            keeper.set_active(False)
        self.assertIsNotNone(process.poll())

    def test_falha_do_sistema_nao_atrapalha_a_tarefa(self) -> None:
        with patch.object(energia, "sistema", return_value=energia.MACOS), \
                patch.object(energia, "popen_isolated", side_effect=OSError("sem caffeinate")), \
                self.assertLogs(energia.log, "WARNING"):
            energia.KeepAwake().set_active(True)


class MainWindowKeepAwakeTests(unittest.TestCase):
    """Sem abrir a janela: no macOS a moldura usa a NSView, que não existe no Qt offscreen."""

    def setUp(self) -> None:
        idle = {"has_active_work": lambda: False}
        self.queue = SimpleNamespace(jobs={})
        self.queue._running = lambda: QueuePage._running(self.queue)
        self.queue.is_running = lambda: QueuePage.is_running(self.queue)
        self.transcription = SimpleNamespace(worker=None, mux_worker=None, _paused=False)
        self.transcription._busy = lambda: TranscriptionPage._busy(self.transcription)
        self.transcription.is_running = lambda: TranscriptionPage.is_running(self.transcription)
        self.window = SimpleNamespace(
            cfg=Settings(), _keep_awake=MagicMock(), queue=self.queue,
            transcription=self.transcription, media_tools=SimpleNamespace(**idle),
            clips=SimpleNamespace(**idle), editor=SimpleNamespace(**idle))

    def _wanted(self) -> bool:
        MainWindow._sync_keep_awake(self.window)
        return bool(self.window._keep_awake.set_active.call_args.args[0])

    def test_download_rodando_segura_e_pausado_nao(self) -> None:
        self.assertFalse(self._wanted())
        self.queue.jobs = {1: SimpleNamespace(active=True, removing=False)}
        self.assertTrue(self._wanted())
        self.queue.jobs[1].active = False
        self.assertFalse(self._wanted())

    def test_transcricao_pausada_nao_segura(self) -> None:
        self.transcription.worker = SimpleNamespace(is_busy=lambda: True)
        self.assertTrue(self._wanted())
        self.transcription._paused = True
        self.assertFalse(self._wanted())

    def test_ferramentas_cortes_e_edicao_seguram(self) -> None:
        for page in ("media_tools", "clips", "editor"):
            with self.subTest(page):
                getattr(self.window, page).has_active_work = lambda: True
                self.assertTrue(self._wanted())
                getattr(self.window, page).has_active_work = lambda: False
                self.assertFalse(self._wanted())

    def test_opcao_desligada_libera(self) -> None:
        self.window.editor.has_active_work = lambda: True
        self.window.cfg.keep_awake = False
        self.assertFalse(self._wanted())


class CudnnPackageTests(unittest.TestCase):
    def test_pacote_sai_sem_a_dll_de_atencao(self) -> None:
        for name in ("build.ps1", ".github/workflows/build.yml"):
            self.assertIn("-Filter 'cudnn_adv64_*.dll' -File -Recurse | Remove-Item",
                          (ROOT / name).read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
