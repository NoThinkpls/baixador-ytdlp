"""O computador não pode dormir no meio de uma tarefa, nem ficar acordado sem motivo."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from baixador_ytdlp import energia
from baixador_ytdlp.config import Settings
from baixador_ytdlp.tools import ToolManager
from baixador_ytdlp.ui.main_window import MainWindow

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
    def test_segura_so_com_tarefa_rodando_e_opcao_ligada(self) -> None:
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            cfg = Settings(history_enabled=False, resume_queue=False, tray_notifications=False,
                           auto_update=False)
            cfg.save = MagicMock()
            window = MainWindow(cfg, ToolManager(bin_dir=Path(folder)))
            window.queue.stop_all = MagicMock()
            window.history.flush = MagicMock()
            window._keep_awake = MagicMock()

            def wanted() -> bool:
                window._sync_keep_awake()
                return bool(window._keep_awake.set_active.call_args.args[0])

            self.assertFalse(wanted())
            window.queue.jobs = {1: MagicMock(active=True, removing=False)}
            self.assertTrue(wanted())
            cfg.keep_awake = False
            self.assertFalse(wanted())
            cfg.keep_awake = True
            window.queue.jobs = {}
            window.transcription.worker = MagicMock()
            self.assertTrue(wanted())
            window.transcription._paused = True
            self.assertFalse(wanted())
            window.transcription.worker = None
            window._skip_close_prompt = window._quitting = True
            window.close()
            self.assertFalse(window._keep_awake.set_active.call_args.args[0])
            window.deleteLater()


class CudnnPackageTests(unittest.TestCase):
    def test_pacote_sai_sem_a_dll_de_atencao(self) -> None:
        for name in ("build.ps1", ".github/workflows/build.yml"):
            self.assertIn("-Filter 'cudnn_adv64_*.dll' -File -Recurse | Remove-Item",
                          (ROOT / name).read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
