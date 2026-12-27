"""Página Editar: marcas na linha do tempo, campos, opções enviadas e traduções."""
from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from baixador_ytdlp.config import Settings
from baixador_ytdlp.gpu import GpuInfo
from baixador_ytdlp.ui import editor_page, i18n
from baixador_ytdlp.ui.editor_page import EditorPage

ROOT = Path(__file__).resolve().parents[1] / "baixador_ytdlp"


class EditorPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "live.mp4"
        self.source.write_bytes(b"x")
        self.cfg = Settings()
        self.cfg.save = lambda *args, **kwargs: None
        self.page = EditorPage(self.cfg)
        self.page.resize(1100, 800)
        self.page._show_error = MagicMock()
        self.addCleanup(self.page.deleteLater)
        # Como se a duração já tivesse sido lida, sem abrir o FFmpeg.
        self.page.source_edit.setText(str(self.source))
        self.page._load_timer.stop()
        self.page._loaded = str(self.source)
        self.page.destination_edit.setText(str(self.source.with_name("saida.mp4")))
        self.page._duration_ready(str(self.source), 3600.0)
        self.page._frame_timer.stop()

    def test_botoes_do_cursor_viram_tempos(self) -> None:
        page = self.page
        page.seek(600)
        page.begin_button.click()
        page.seek(3000.5)
        page.finish_button.click()
        page.seek(1260)
        page.cut_button.click()
        self.assertEqual(page.cut_button.text(), "Tirar até aqui")
        page.seek(1200)                       # voltou o cursor: o trecho é o mesmo
        page.cut_button.click()
        options = page._options()
        self.assertEqual((options.start, options.end), (600, 3000.5))
        self.assertEqual(options.removed, ((1200, 1260),))
        self.assertIn("39:00", page.summary.text())
        self.assertEqual(page.timeline.removed, [(1200, 1260)])
        page.rows[0].drop.click()
        self.assertEqual(page._options().removed, ())

    def test_trecho_pela_metade_nao_e_ignorado_ao_salvar(self) -> None:
        self.page.toolchain = object()
        self.page.seek(100)
        self.page.cut_button.click()
        with patch.object(editor_page, "EditWorker") as worker:
            self.page._run()
        worker.assert_not_called()
        self.page._show_error.assert_called_once()

    def test_tempo_invalido_aparece_antes_de_comecar(self) -> None:
        self.page.toolchain = object()
        self.page.start_edit.setText("50:00")
        self.page.end_edit.setText("10:00")
        self.assertIn("posterior", self.page.summary.text())
        with patch.object(editor_page, "EditWorker") as worker:
            self.page._run()
        worker.assert_not_called()

    def test_salvar_envia_as_escolhas_e_guarda_para_a_proxima(self) -> None:
        page = self.page
        page.toolchain = object()
        page.fade_in_combo.setCurrentIndex(page.fade_in_combo.findData(3.0))
        page.compressor_combo.setCurrentIndex(page.compressor_combo.findData("medium"))
        page.codec_combo.setCurrentIndex(page.codec_combo.findData("hevc"))
        page.gpu_switch.setChecked(False)
        with patch.object(editor_page, "EditWorker") as worker:
            worker.return_value.isRunning.return_value = False
            page._run()
        options, _toolchain, preview = worker.call_args.args[:3]
        self.assertEqual((options.fade_in, options.compressor, options.video_codec,
                          options.use_gpu, preview), (3.0, "medium", "hevc", False, ""))
        self.assertEqual((self.cfg.editor_fade_in, self.cfg.editor_compressor,
                          self.cfg.editor_use_gpu), (3.0, "medium", False))
        page.worker = None

    def test_trocar_de_video_zera_as_marcas(self) -> None:
        self.page.start_edit.setText("10:00")
        self.page._add_row("20:00", "21:00")
        self.page.source_edit.setText("")
        self.page.toolchain = object()
        self.page._load()
        self.assertEqual((self.page.start_edit.text(), self.page.rows), ("", []))
        self.assertFalse(self.page.run_button.isEnabled())

    def test_linha_do_tempo_arrasta_alcas_e_aproxima(self) -> None:
        page, timeline = self.page, self.page.timeline
        timeline.resize(1000, 118)
        timeline.set_wave(np.full(14400, 3000, dtype=np.float32), 0.25)
        timeline.grab()                       # desenha sem erro

        def mouse(kind, x: float) -> None:
            point = QPointF(x, 60)
            event = QMouseEvent(kind, point, point, Qt.MouseButton.LeftButton,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(timeline, event)

        mouse(QEvent.Type.MouseButtonPress, 1)
        mouse(QEvent.Type.MouseMove, 250)
        mouse(QEvent.Type.MouseButtonRelease, 250)
        self.assertEqual(page.start_edit.text(), "15:00")
        mouse(QEvent.Type.MouseButtonPress, 500)
        mouse(QEvent.Type.MouseButtonRelease, 500)
        self.assertAlmostEqual(timeline.position, 1800, delta=1)
        QTest.keyClick(timeline, Qt.Key.Key_Right)
        self.assertAlmostEqual(timeline.position, 1801, delta=1)
        for _ in range(20):
            timeline.zoom(0.5)
        first, last = timeline.view
        self.assertAlmostEqual(last - first, 10, delta=0.01)
        self.assertTrue(first <= timeline.position <= last)
        timeline.show_all()
        self.assertEqual(timeline.view, (0, 3600))

    def test_placa_de_video_encontrada_aparece_pelo_nome(self) -> None:
        self.page.set_gpu(GpuInfo(encoders=["h264_videotoolbox"]))
        self.assertIn("VideoToolbox", self.page.gpu_row.subtitle.text())
        self.page.codec_combo.setCurrentIndex(self.page.codec_combo.findData("av1"))
        self.assertIn("CPU", self.page.gpu_row.subtitle.text())

    def test_todo_texto_tem_traducao_em_ingles(self) -> None:
        missing = set()
        for name in ("ui/editor_page.py", "ui/timeline.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id in {"tr", "Button", "Headline", "Muted", "SettingRow",
                                             "SectionLabel", "TextField", "PageHeader",
                                             "IconButton"}):
                    texts = [arg.value for arg in node.args[1 if node.func.id == "IconButton"
                                                            else 0:][:2]
                             if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
                    missing |= {text for text in texts if " " in text and text not in i18n.EN}
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
