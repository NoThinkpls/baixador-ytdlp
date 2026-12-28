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
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QBoxLayout

from baixador_ytdlp.config import Settings
from baixador_ytdlp.editor import AudioPlan, Piece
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

    def test_formato_de_audio_troca_a_extensao_e_esconde_o_video(self) -> None:
        page = self.page
        page.format_combo.setCurrentIndex(page.format_combo.findData(".mp3"))
        self.assertEqual(Path(page.destination_edit.text()).name, "saida.mp3")
        self.assertTrue(page._options().audio_only)
        self.assertTrue(page.codec_row.isHidden() and page.gpu_row.isHidden())
        self.assertFalse(page.quality_row.isHidden())
        self.assertEqual(page.run_button.text(), "Salvar áudio")
        page.destination_edit.setText(str(self.source.with_name("aula 1.5.wav")))   # digitando
        self.assertEqual(page.format_combo.currentData(), ".wav")
        self.assertTrue(page.quality_row.isHidden())
        page.destination_edit.setText(str(self.source.with_name("aula 1.5")))
        page.format_combo.setCurrentIndex(page.format_combo.findData(".mkv"))
        self.assertEqual(Path(page.destination_edit.text()).name, "aula 1.5.mkv")
        self.assertFalse(page.codec_row.isHidden())
        self.assertEqual(page.run_button.text(), "Salvar vídeo")

    def _mouse(self, widget, kind, x: float, y: float) -> None:
        point = QPointF(x, y)
        QApplication.sendEvent(widget, QMouseEvent(
            kind, point, widget.mapToGlobal(point), Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def test_volume_arrastado_no_medidor(self) -> None:
        page, meter = self.page, self.page.meter
        page._playing_edited, page._playing_gain = True, 0.0
        self._mouse(meter, QEvent.Type.MouseButtonPress, meter.FADER, meter._gain_y(0))
        self._mouse(meter, QEvent.Type.MouseMove, meter.FADER, meter._gain_y(6))
        self.assertAlmostEqual(page.player.trim, 6.0, delta=0.5)          # já se ouve
        self._mouse(meter, QEvent.Type.MouseButtonRelease, meter.FADER, meter._gain_y(6))
        self.assertAlmostEqual(page._options().gain, 6.0, delta=0.5)
        self.assertEqual(page.gain_step.value(), page._options().gain)
        page.gain_step.setValue(-2.5)
        self.assertEqual(meter.gain, -2.5)
        QTest.keyClick(meter, Qt.Key.Key_Up)
        self.assertEqual(page._options().gain, -2.0)
        self._mouse(meter, QEvent.Type.MouseButtonDblClick, meter.FADER, meter._gain_y(0))
        self.assertEqual(page._options().gain, 0.0)
        meter.set_levels(-30, -20, -18, -8, -2)
        meter.grab()                                                      # desenha sem erro

    def test_limiar_arrastado_vira_compressor_personalizado(self) -> None:
        page, meter = self.page, self.page.meter
        page._loudness_ready(page._loaded, np.full(36000, -35, dtype=np.float32))
        self.assertIsNone(meter.threshold)
        page.compressor_combo.setCurrentIndex(page.compressor_combo.findData("medium"))
        self.assertAlmostEqual(meter.threshold, -39, delta=0.1)     # -24 depois de +15 dB
        self.assertTrue(all(row.isHidden() for row in page._compressor_rows))
        self._mouse(meter, QEvent.Type.MouseButtonPress, 20, meter._level_y(-39))
        self._mouse(meter, QEvent.Type.MouseMove, 20, meter._level_y(-45))
        self._mouse(meter, QEvent.Type.MouseButtonRelease, 20, meter._level_y(-45))
        options = page._options()
        self.assertEqual(options.compressor, "custom")
        self.assertAlmostEqual(options.custom.threshold, -45, delta=1)
        self.assertEqual((options.custom.ratio, options.custom.attack, options.custom.release),
                         (3, 10, 200))                              # o resto veio do "médio"
        self.assertFalse(any(row.isHidden() for row in page._compressor_rows))

    def test_player_redimensiona_pelo_canto_e_guarda_o_tamanho(self) -> None:
        page, frame = self.page, self.page.frame
        page.show()
        page.resize(1500, 800)
        before, clicks = frame.width(), []
        frame.clicked.connect(lambda: clicks.append(True))
        corner = (frame.width() - 6, frame.height() - 6)
        self._mouse(frame, QEvent.Type.MouseButtonPress, *corner)
        self._mouse(frame, QEvent.Type.MouseMove, corner[0] + 240, corner[1])
        self._mouse(frame, QEvent.Type.MouseButtonRelease, corner[0] + 240, corner[1])
        self.assertEqual(frame.width(), before + 240)
        self.assertEqual(frame.height(), round(frame.width() * 9 / 16))
        self.assertEqual((self.cfg.editor_player_width, clicks), (before + 240, []))
        self.assertEqual(page.player.size, (960, 540))              # imagem acompanha
        page.resize(800, 700)                                       # janela menor: cabe
        self.assertLess(frame.width(), 520)
        page.resize(1500, 800)
        self.assertEqual(frame.width(), before + 240)               # e volta ao escolhido

    def _settle(self) -> None:
        for _ in range(8):               # o Qt refaz a largura mínima em algumas voltas
            QApplication.processEvents()

    def test_botoes_mudam_de_lugar_sem_alargar_a_pagina(self) -> None:
        page = self.page
        page.show()
        for width in (1500, 1100, 900, 700):
            page.resize(width, 800)
            self._settle()
            with self.subTest(width):
                self.assertLessEqual(page.page.body.width(), page.page.viewport().width())
        page.resize(1100, 800)
        for button in (page.begin_button, page.finish_button, page.cut_button):
            button.setMinimumWidth(340)          # fonte ou idioma de textos largos
        self._settle()
        page._place_player()
        self._settle()
        self.assertEqual(page.control_lines[1].direction(), QBoxLayout.Direction.TopToBottom)
        self.assertLessEqual(page.page.body.width(), page.page.viewport().width())

    def test_tela_cheia_mostra_o_mesmo_e_sai_com_esc(self) -> None:
        page = self.page
        page._open_full()
        full = page._full
        self.assertTrue(full.isVisible())
        full.view.setFixedSize(1920, 1080)
        full.sized.emit()
        self.assertEqual(page.player.size, (1280, 720))
        image = QImage(64, 36, QImage.Format.Format_RGB888)
        page.player.frame_ready.emit(image)
        self.assertEqual(full.view.image.size(), image.size())
        with patch.object(page, "seek") as seek:
            QTest.keyClick(full, Qt.Key.Key_Right)
        seek.assert_called_once_with(page.timeline.position + 5)
        QTest.keyClick(full, Qt.Key.Key_Escape)
        self.assertFalse(full.isVisible())
        self.assertEqual(page.player.size, (640, 360))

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
        self._settle()
        timeline.resize(1000, 118)
        timeline.set_wave(np.full(14400, 3000, dtype=np.float32), 0.25)
        timeline.grab()                       # desenha sem erro
        width = timeline.width()              # o layout pode ter dado outra largura

        def mouse(kind, x: float) -> None:
            point = QPointF(x, 60)
            event = QMouseEvent(kind, point, point, Qt.MouseButton.LeftButton,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(timeline, event)

        mouse(QEvent.Type.MouseButtonPress, 1)
        mouse(QEvent.Type.MouseMove, width / 4)
        mouse(QEvent.Type.MouseButtonRelease, width / 4)
        self.assertEqual(page.start_edit.text(), "15:00")
        mouse(QEvent.Type.MouseButtonPress, width / 2)
        mouse(QEvent.Type.MouseButtonRelease, width / 2)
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

    def test_player_recebe_os_ajustes_ou_o_original(self) -> None:
        page = self.page
        page.toolchain = MagicMock(ffmpeg="ffmpeg")
        page.start_edit.setText("10:00")
        page.end_edit.setText("30:00")
        page._add_row("15:00", "16:00")
        page._loudness_ready(page._loaded, np.full(36000, -30, dtype=np.float32))
        with patch.object(page.player, "play") as play:
            page.seek(930)                    # dentro do trecho tirado: vai para depois dele
            page.play_button.click()
            _ffmpeg, options, pieces, plan, position = play.call_args.args
            self.assertEqual([(p.start, p.end) for p in pieces], [(600, 900), (960, 1800)])
            self.assertEqual(position, 300)
            self.assertAlmostEqual(plan.post_gain, 16, delta=0.5)      # de -30 para -14
            self.assertGreater(options.fade_in, 0)
            page._player_moved(301)
            self.assertEqual(page.timeline.position, 961)
            page.adjusted_switch.setChecked(False)
            page._play()
            _ffmpeg, options, pieces, plan, position = play.call_args.args
            self.assertEqual((pieces[0].start, pieces[0].end, position), (0, 3600, 961))
            self.assertEqual((plan.filters(), options.fade_in), (AudioPlan().filters(), 0))
            page.seek(1000)
            page.check_button.click()         # só há uma emenda: 3 s antes dela
            self.assertEqual(play.call_args.args[4], 297)
            self.assertTrue(page.adjusted_switch.isChecked())

    def test_mudar_um_ajuste_tocando_vale_na_hora(self) -> None:
        page = self.page
        page.toolchain = MagicMock(ffmpeg="ffmpeg")
        page.player._playing = True
        page._replay_timer.stop()
        page.fade_in_combo.setCurrentIndex(page.fade_in_combo.findData(3.0))
        self.assertTrue(page._replay_timer.isActive())
        with patch.object(page.player, "play") as play:
            page._replay()
        self.assertEqual(play.call_args.args[1].fade_in, 3.0)
        page.player._playing = False

    def test_sem_saida_de_som_do_qt_usa_o_player_do_sistema(self) -> None:
        with patch.object(editor_page.player, "available", return_value=False):
            page = EditorPage(self.cfg)
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.play_button.isHidden())
        self.assertFalse(page.watch_button.isHidden())

    def test_onda_ajustada_mostra_o_ganho_e_os_fades(self) -> None:
        timeline = self.page.timeline
        timeline.set_wave(np.full(14400, 328, dtype=np.float32), 0.25)      # -40 dB
        timeline.set_adjustment([Piece(100, 200)], AudioPlan(post_gain=20, limit=True), 10, 0)
        self.assertEqual(timeline.adjusted[0], 0)                           # fora do vídeo final
        self.assertAlmostEqual(timeline.adjusted[600], 40 / 60, delta=0.02)
        self.assertLess(timeline.adjusted[401], timeline.adjusted[430])
        timeline.add_thumb(150.0, bytes(96 * 54 * 3))
        timeline.grab()

    def test_placa_de_video_encontrada_aparece_pelo_nome(self) -> None:
        self.page.set_gpu(GpuInfo(encoders=["h264_videotoolbox"]))
        self.assertIn("VideoToolbox", self.page.gpu_row.subtitle.text())
        self.page.codec_combo.setCurrentIndex(self.page.codec_combo.findData("av1"))
        self.assertIn("CPU", self.page.gpu_row.subtitle.text())

    def test_todo_texto_tem_traducao_em_ingles(self) -> None:
        missing = set()
        for name in ("ui/editor_page.py", "ui/timeline.py", "ui/mixer.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id in {"tr", "Button", "Headline", "Muted", "SettingRow",
                                             "SectionLabel", "TextField", "PageHeader",
                                             "IconButton", "PrimaryButton"}):
                    texts = [arg.value for arg in node.args[1 if node.func.id == "IconButton"
                                                            else 0:][:2]
                             if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
                    missing |= {text for text in texts if " " in text and text not in i18n.EN}
        self.assertEqual(missing, set())


if __name__ == "__main__":
    unittest.main()
