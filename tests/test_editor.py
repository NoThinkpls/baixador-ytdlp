"""Editar vídeo: tempos, som medido e o FFmpeg de verdade gerando o arquivo."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from dataclasses import replace
from enum import Enum
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QEventLoop, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication

from baixador_ytdlp import editor
from baixador_ytdlp.media_tools import media_duration
from baixador_ytdlp.editor import (AudioPlan, Piece, EditError, EditOptions, compressor_plan,
                                   final_plan, kept_pieces, parse_loudness, parse_moment,
                                   preview_pieces, render_command, total_length)
from baixador_ytdlp.tools import Toolchain
from baixador_ytdlp.ui.player import LivePlayer, block_levels, with_gain
from baixador_ytdlp.workers import (CompressorSampleWorker, EditWorker, ThumbnailStripWorker,
                                    WaveformWorker)

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")


def options(**changes) -> EditOptions:
    return replace(EditOptions(Path("live.mp4"), Path("saida.mp4")), **changes)


class TemposTests(unittest.TestCase):
    def spans(self, duration: float = 100.0, **changes) -> list[tuple[float, float]]:
        return [(piece.start, piece.end) for piece in kept_pieces(options(**changes), duration)]

    def test_inicio_fim_e_trechos_do_meio(self) -> None:
        self.assertEqual(self.spans(), [(0, 100)])                      # nada marcado = tudo
        self.assertEqual(self.spans(start=10, end=90), [(10, 90)])
        self.assertEqual(self.spans(start=10, end=500), [(10, 100)])    # passa do fim: até o fim
        self.assertEqual(self.spans(start=10, end=90, removed=((50, 60), (20, 30))),
                         [(10, 20), (30, 50), (60, 90)])                # fora de ordem

    def test_trechos_sobrepostos_ou_nas_pontas(self) -> None:
        self.assertEqual(self.spans(removed=((20, 40), (30, 50), (25, 28))), [(0, 20), (50, 100)])
        self.assertEqual(self.spans(start=10, end=90, removed=((0, 15), (85, 95), (95, 99))),
                         [(15, 85)])
        self.assertEqual(self.spans(removed=((20, 40), (40.05, 50))), [(0, 20), (50, 100)])

    def test_so_as_emendas_do_meio_sao_marcadas(self) -> None:
        pieces = kept_pieces(options(start=10, removed=((20, 30),)), 100)
        self.assertEqual([(p.joint_in, p.joint_out) for p in pieces], [(False, True), (True, False)])

    def test_tempos_impossiveis_sao_recusados(self) -> None:
        for changes in ({"start": 100}, {"start": 50, "end": 40}, {"removed": ((30, 20),)},
                        {"removed": ((0, 100),)}):
            with self.subTest(changes), self.assertRaises(EditError):
                self.spans(**changes)
        with self.assertRaises(EditError):
            self.spans(duration=0)
        for text in ("", "abc", "1:99"):
            with self.subTest(text), self.assertRaises(EditError):
                parse_moment(text)
        self.assertEqual(parse_moment("1:02:03,5"), 3723.5)

    def test_previa_mostra_pontas_e_emendas(self) -> None:
        pieces = preview_pieces([Piece(0, 1000, joint_out=True), Piece(1100, 1105, True, True),
                                 Piece(1200, 3000, joint_in=True)])
        self.assertEqual([(p.start, p.end) for p in pieces],
                         [(0, 6), (996, 1000), (1100, 1105), (1200, 1204), (2994, 3000)])
        self.assertLess(total_length(pieces), 60)

    def test_validacao_do_destino_e_das_opcoes(self) -> None:
        for changes in ({"destination": Path("a.webm")}, {"destination": Path("live.mp4")},
                        {"fade_in": 11}, {"leveling": "-1"}, {"joint": "x"},
                        {"video_codec": "av1", "destination": Path("a.mov")}):
            with self.subTest(changes), self.assertRaises(EditError):
                editor.validate(options(**changes))


class PlayerTests(unittest.TestCase):
    PIECES = [Piece(10, 20, joint_out=True), Piece(30, 50, joint_in=True)]

    def test_posicao_do_video_final_para_o_original_e_de_volta(self) -> None:
        for edited, source in ((0, 10), (5, 15), (12, 32), (30, 50)):
            self.assertAlmostEqual(editor.edited_to_source(self.PIECES, edited), source)
            self.assertAlmostEqual(editor.source_to_edited(self.PIECES, source), edited)
        self.assertEqual(editor.source_to_edited(self.PIECES, 25), 10)   # tirado: próxima parte
        self.assertEqual(editor.source_to_edited(self.PIECES, 2), 0)

    def test_tocar_do_meio_segue_do_ponto_certo(self) -> None:
        rest = editor.pieces_from(self.PIECES, 12)
        self.assertEqual([(piece.start, piece.end) for piece in rest], [(32, 50)])
        many = [Piece(i * 10, i * 10 + 5) for i in range(40)]
        self.assertEqual(len(editor.pieces_from(many, 0)), editor.MAX_LIVE_PIECES)

    def test_amostra_do_compressor_fica_no_que_foi_mantido(self) -> None:
        pieces = [Piece(100, 1000), Piece(2000, 2003), Piece(3000, 4000)]
        sample = editor.sample_pieces(pieces)
        self.assertEqual(len(sample), editor.SAMPLE_WINDOWS)
        for item in sample:
            self.assertTrue(any(p.start <= item.start < item.end <= p.end for p in pieces))


class SomTests(unittest.TestCase):
    def test_compressor_recebe_o_som_num_nivel_conhecido(self) -> None:
        opts = options(compressor="medium")
        self.assertAlmostEqual(compressor_plan(opts, -35.0).pre_gain, 15.0)
        self.assertAlmostEqual(compressor_plan(opts, -10.0).pre_gain, -10.0)
        self.assertEqual(compressor_plan(options(), -35.0), AudioPlan())

    def test_volume_final(self) -> None:
        self.assertAlmostEqual(final_plan(options(), AudioPlan(), -30.0, -30.0).post_gain, 16.0)
        # "manter o volume" com compressor devolve o volume que o som tinha
        keep = options(leveling="off", compressor="light")
        self.assertAlmostEqual(final_plan(keep, AudioPlan(), -28.0, -22.0).post_gain, -6.0)
        # silêncio ou medição que falhou não vira ganho gigante
        self.assertEqual(final_plan(options(), AudioPlan(), -70.0, -70.0).post_gain, 0.0)
        self.assertEqual(final_plan(options(), AudioPlan(), None, None).post_gain, 0.0)

    def test_volume_a_mao_soma_e_dispensa_a_medicao(self) -> None:
        self.assertAlmostEqual(
            final_plan(options(gain=-3.0), AudioPlan(), -30.0, -30.0).post_gain, 13.0)
        only = options(leveling="off", gain=6.0)
        self.assertFalse(editor.needs_measure(only))
        self.assertTrue(editor.wants_audio_work(only))
        plan = final_plan(only, AudioPlan(), None, None)
        self.assertEqual((plan.post_gain, plan.limit), (6.0, True))
        self.assertEqual(editor.estimated_plan(only, np.full(100, -30.0), [Piece(0, 10)]), plan)

    def test_limiar_personalizado_vale_no_volume_do_original(self) -> None:
        custom = editor.Compressor(-40, 4, 20, 300)
        plan = compressor_plan(options(compressor="custom", custom=custom), -35.0)
        self.assertEqual(plan.pre_gain, 0.0)
        self.assertEqual(plan.filters(), [
            "acompressor=threshold=-40dB:ratio=4:attack=20:release=300:knee=6"])
        # Curva: 8 dB acima do limiar viram 2.
        self.assertAlmostEqual(float(editor.apply_plan(np.array([-32.0]), plan)[0]), -38.0)
        for bad in ({"gain": 40.0}, {"custom": editor.Compressor(5, 3, 10, 200)}):
            with self.subTest(bad), self.assertRaises(EditError):
                editor.validate(options(**bad))

    def test_leitura_do_ebur128(self) -> None:
        self.assertEqual(parse_loudness(["Integrated loudness:", "I:         -23.4 LUFS",
                                         "Threshold: -33.6 LUFS"]), -23.4)
        self.assertIsNone(parse_loudness(["nada"]))


class ComandoTests(unittest.TestCase):
    PIECES = [Piece(10, 40, joint_out=True), Piece(50, 90, joint_in=True)]

    def test_busca_antes_da_entrada_e_so_arquivos_locais(self) -> None:
        command = render_command(Path("ffmpeg"), options(), self.PIECES, AudioPlan())
        self.assertEqual(command.count("-i"), 2)
        self.assertEqual(command.count("-protocol_whitelist"), 2)
        self.assertLess(command.index("-ss"), command.index("-i"))   # não decodifica o que veio antes
        self.assertIn("-n", command)                                 # nunca sobrescreve

    def test_codec_da_placa_de_video(self) -> None:
        casos = {"h264_nvenc": ("-cq", "p5"), "hevc_videotoolbox": ("-q:v", "hvc1"),
                 "h264_amf": ("-qp_i",), "h264_qsv": ("-global_quality",)}
        for encoder, expected in casos.items():
            command = render_command(
                Path("ffmpeg"), options(video_codec=encoder.split("_")[0]), self.PIECES,
                AudioPlan(), video_encoder=encoder)
            with self.subTest(encoder):
                self.assertEqual(command[command.index("-c:v") + 1], encoder)
                self.assertNotIn("-crf", command)
                for item in expected:
                    self.assertIn(item, command)

    def test_fade_do_som_vem_depois_do_nivelamento(self) -> None:
        command = render_command(Path("ffmpeg"), options(), self.PIECES,
                                 AudioPlan(post_gain=8, limit=True))
        graph = command[command.index("-filter_complex") + 1]
        tail = graph[graph.index("[ac]"):]
        self.assertLess(tail.index("alimiter"), tail.index("afade"))


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg/ffprobe não instalados")
class EditorComFfmpegRealTests(unittest.TestCase):
    """Uma "live" de 60 s: música alta (0-20), fala baixa (20-50) e música alta (50-60)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.live = cls.root / "live.mp4"
        subprocess.run(
            [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=white:s=320x180:r=30:d=60",
             "-f", "lavfi", "-i",
             "sine=f=300:d=60,volume='if(between(t,20,50),0.1,4)':eval=frame",
             "-c:v", "libx264", "-preset", "ultrafast", "-g", "250", "-c:a", "aac",
             str(cls.live)], check=True)
        cls.tc = Toolchain(ytdlp=cls.root / "yt-dlp", ffmpeg=Path(FFMPEG),
                           ffprobe=Path(FFPROBE), bin_dir=cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.folder.cleanup()

    def cut(self, name: str, preview: str = "", **changes) -> Path:
        base = EditOptions(self.live, self.root / name, start=20, end=50, use_gpu=False,
                             removed=((30.0, 35.0),))
        worker = EditWorker(replace(base, **changes), self.tc, preview)
        done, errors = [], []
        worker.finished_ok.connect(done.append, Qt.ConnectionType.DirectConnection)
        worker.failed.connect(errors.append, Qt.ConnectionType.DirectConnection)
        worker.run()
        self.assertEqual(errors, [])
        return Path(done[0])

    def loudness(self, path: Path, start: float, length: float) -> float:
        text = subprocess.run(
            [FFMPEG, "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(path), "-vn",
             "-af", "ebur128=framelog=verbose", "-f", "null", "-"],
            capture_output=True, text=True, check=True).stderr
        return parse_loudness(text.splitlines()) or 0.0

    def brightness(self, path: Path, moment: float) -> int:
        raw = subprocess.run(
            [FFMPEG, "-v", "error", "-ss", str(moment), "-i", str(path), "-frames:v", "1",
             "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"],
            capture_output=True, check=True).stdout
        return raw[0]

    def streams(self, path: Path) -> dict[str, float]:
        text = subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of",
             "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
        return {kind: float(value) for kind, value in re.findall(r"(\w+),([\d.]+)", text)}

    def test_corta_nivela_e_faz_os_fades(self) -> None:
        output = self.cut("corte.mp4")
        lengths = self.streams(output)
        self.assertAlmostEqual(lengths["video"], 25.0, delta=0.1)
        self.assertAlmostEqual(lengths["audio"], lengths["video"], delta=0.1)   # em sincronia
        # A música alta ficou de fora da medição: a fala baixa chega ao alvo do YouTube.
        self.assertAlmostEqual(self.loudness(output, 4, 16), -14.0, delta=1.0)
        self.assertLess(self.brightness(output, 0.0), 30)       # começa no preto
        self.assertGreater(self.brightness(output, 5.0), 220)
        self.assertGreater(self.brightness(output, 10.0), 220)  # emenda em corte seco
        self.assertLess(self.brightness(output, 24.9), 40)      # termina no preto

    def test_so_o_audio_com_os_mesmos_cortes_e_ajustes(self) -> None:
        for suffix, codec in ((".mp3", "mp3"), (".m4a", "aac"), (".opus", "opus"),
                              (".flac", "flac"), (".wav", "pcm_s16le")):
            with self.subTest(suffix):
                output = self.cut(f"som{suffix}", compressor="light")
                kinds = subprocess.run(
                    [FFPROBE, "-v", "error", "-show_entries", "stream=codec_name", "-of",
                     "csv=p=0", str(output)], capture_output=True, text=True,
                    check=True).stdout.split()
                self.assertEqual(kinds, [codec])            # sem faixa de vídeo
                self.assertAlmostEqual(media_duration(output, self.tc), 25.0, delta=0.1)
                self.assertAlmostEqual(self.loudness(output, 4, 16), -14.0, delta=1.0)
                self.assertLess(self.loudness(output, 0, 0.5), -20)      # fade in

    def test_volume_a_mao_e_compressor_personalizado(self) -> None:
        original = self.loudness(self.live, 24, 5)
        louder = self.cut("mais-alto.wav", leveling="off", gain=5.0)
        self.assertAlmostEqual(self.loudness(louder, 4, 5), original + 5, delta=0.7)
        custom = self.cut("a-mao.wav", leveling="-16", gain=-4.0, compressor="custom",
                          custom=editor.Compressor(-45, 4, 10, 200))
        self.assertAlmostEqual(self.loudness(custom, 4, 16), -20.0, delta=1.0)

    def test_compressor_e_emenda_escurecida(self) -> None:
        output = self.cut("comp.mp4", compressor="strong", joint="dip", leveling="-16",
                          fade_in=0, fade_out=0)
        self.assertAlmostEqual(self.loudness(output, 2, 7), -16.0, delta=1.0)
        self.assertGreater(self.brightness(output, 0.0), 220)
        self.assertLess(self.brightness(output, 10.0), 60)

    def test_manter_o_volume_original(self) -> None:
        output = self.cut("igual.mp4", compressor="medium", leveling="off")
        self.assertAlmostEqual(self.loudness(output, 4, 5), self.loudness(self.live, 24, 5),
                               delta=1.0)

    def test_previa_das_emendas(self) -> None:
        output = self.cut("previa.mp4", preview="joints", removed=((34.0, 35.0),), start=0, end=0)
        self.assertAlmostEqual(media_duration(output, self.tc), 20.0, delta=0.2)

    def test_gpu_que_falha_cai_na_cpu(self) -> None:
        with patch.object(EditWorker, "_encoder", return_value="h264_nvenc"):
            output = self.cut("reserva.mp4", removed=())
        self.assertAlmostEqual(media_duration(output, self.tc), 30.0, delta=0.1)

    def test_erro_nao_deixa_arquivo_nem_apaga_o_que_ja_existia(self) -> None:
        existing = self.root / "existente.mp4"
        existing.write_bytes(b"da pessoa")
        for destination, tc in ((existing, self.tc),
                                (self.root / "falha.mp4", replace(self.tc, ffmpeg=Path(FFPROBE)))):
            errors = []
            worker = EditWorker(EditOptions(self.live, destination, use_gpu=False), tc)
            worker.failed.connect(errors.append, Qt.ConnectionType.DirectConnection)
            worker.run()
            self.assertEqual(len(errors), 1)
        self.assertEqual(existing.read_bytes(), b"da pessoa")
        self.assertFalse((self.root / "falha.mp4").exists())

    def player_plan(self, **changes) -> tuple[EditOptions, list[Piece], AudioPlan]:
        """O que a página faz ao tocar: volume do original, estimativa e amostra do compressor."""
        base = replace(EditOptions(self.live, self.root / "x.mp4", start=20, end=50,
                                   removed=((30.0, 35.0),)), **changes)
        pieces = kept_pieces(base, 60.0)
        worker = WaveformWorker(self.live, self.tc)
        levels, corrections = [], []
        worker.loudness_ready.connect(levels.append, Qt.ConnectionType.DirectConnection)
        worker.run()
        plan = compressor_plan(base, editor.loudness_of(editor.kept_levels(levels[-1], pieces)))
        sample = editor.sample_pieces(pieces)
        estimate = editor.loudness_of(
            editor.apply_plan(editor.kept_levels(levels[-1], sample), plan))
        measure = CompressorSampleWorker("k", base, sample, plan, estimate, self.tc)
        measure.measured.connect(lambda _key, value: corrections.append(value),
                                 Qt.ConnectionType.DirectConnection)
        measure.run()
        return base, pieces, editor.estimated_plan(base, levels[-1], pieces, corrections[0])

    def test_player_toca_o_mesmo_que_o_arquivo_final(self) -> None:
        choices = {"compressor": "strong", "joint": "dip", "leveling": "-14"}
        base, pieces, plan = self.player_plan(**choices)
        final = self.cut("igual-ao-player.mp4", **choices)
        video, audio = editor.live_commands(Path(FFMPEG), base, pieces, plan, 0.0, 25.0)
        sound = subprocess.run(audio, capture_output=True, check=True).stdout
        self.assertAlmostEqual(len(sound) / 4 / editor.LIVE_RATE, 25.0, delta=0.1)
        raw = self.root / "player.wav"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "s16le", "-ar", str(editor.LIVE_RATE),
                        "-ac", "2", "-i", "-", str(raw)], input=sound, check=True)
        self.assertAlmostEqual(self.loudness(raw, 0, 25), self.loudness(final, 0, 25), delta=0.7)
        picture = subprocess.run(video, capture_output=True, check=True).stdout
        size = editor.LIVE_SIZE[0] * editor.LIVE_SIZE[1] * 3
        self.assertAlmostEqual(len(picture) / size, 25 * editor.LIVE_FPS, delta=3)
        for moment in (0.0, 0.5, 5.0, 10.0, 15.0, 24.5):     # fades, emenda e meio
            start = round(moment * editor.LIVE_FPS) * size
            shown = np.frombuffer(picture[start:start + size], dtype=np.uint8).mean()
            with self.subTest(moment):
                self.assertAlmostEqual(shown, self.brightness(final, moment), delta=14)

    def test_player_comeca_no_meio_sem_repetir_o_fade(self) -> None:
        base = EditOptions(self.live, self.root / "x.mp4", fade_in=3, fade_out=0)
        rest = editor.pieces_from([Piece(20, 50)], 10)
        video, _audio = editor.live_commands(Path(FFMPEG), base, rest, AudioPlan(), 10, 30)
        with subprocess.Popen(video, stdout=subprocess.PIPE) as process:
            frame = process.stdout.read(editor.LIVE_SIZE[0] * editor.LIVE_SIZE[1] * 3)
            process.kill()
        self.assertGreater(np.frombuffer(frame, dtype=np.uint8).mean(), 220)

    def test_player_toca_ate_o_fim_e_encerra_o_ffmpeg(self) -> None:
        player, loop = LivePlayer(), QEventLoop()
        frames, positions, ended = [], [], []
        player.frame_ready.connect(lambda _image: frames.append(player.position))
        player.position_changed.connect(positions.append)
        player.finished.connect(lambda: (ended.append(True), loop.quit()))
        player.failed.connect(lambda _message: loop.quit())
        QTimer.singleShot(15000, loop.quit)
        pieces = [Piece(index * 2, index * 2 + 0.25) for index in range(8)]   # 2 levas
        base = EditOptions(self.live, self.root / "x.mp4")
        with patch("baixador_ytdlp.ui.player.HAS_SOUND", False):
            player.play(Path(FFMPEG), base, pieces, AudioPlan(), 0.5)
            loop.exec()
        self.assertEqual(ended, [True])
        self.assertFalse(player.playing)
        self.assertGreater(len(frames), 20)
        self.assertEqual(positions, sorted(positions))
        self.assertAlmostEqual(positions[-1], 2.0, delta=0.01)
        player.play(Path(FFMPEG), base, pieces, AudioPlan(), 0)
        processes = [player._video.process, player._audio.process]
        player.stop()
        for process in processes:
            process.wait(5)

    def test_player_maior_entrega_imagem_maior_e_cai_se_nao_der_conta(self) -> None:
        player, loop, sizes = LivePlayer(), QEventLoop(), []
        player.size = (1280, 720)
        player.frame_ready.connect(
            lambda image: (sizes.append((image.width(), image.height())), loop.quit()))
        QTimer.singleShot(10000, loop.quit)
        with patch("baixador_ytdlp.ui.player.HAS_SOUND", False):
            player.play(Path(FFMPEG), EditOptions(self.live, self.root / "x.mp4"),
                        [Piece(5, 50)], AudioPlan(), 0)
            loop.exec()
            self.assertEqual(sizes[0], (1280, 720))
            player._clock = player._shown / editor.LIVE_FPS + 3      # a imagem ficou para trás
            self.assertTrue(player._check_stall())
            self.assertEqual(player._size, (960, 540))
            self.assertTrue(player.playing)
            player.stop()

    def test_niveis_por_canal_e_volume_na_hora(self) -> None:
        samples = np.zeros((960, 2), dtype="<i2")
        samples[:, 0] = 16384                                   # -6 dB só na esquerda
        power, peak = block_levels(samples.tobytes())
        self.assertAlmostEqual(20 * np.log10(peak[0]), -6.0, delta=0.1)
        self.assertEqual((power[1], peak[1]), (0.0, 0.0))
        louder = np.frombuffer(with_gain(samples.tobytes(), 4.0), dtype="<i2")
        self.assertLessEqual(louder.max(), editor.PEAK_LIMIT * 32767)      # nunca estoura
        half = np.frombuffer(with_gain(samples.tobytes(), 0.5), dtype="<i2")
        self.assertEqual(half.max(), 8192)

    def test_som_do_player_chega_na_placa(self) -> None:
        """O erro do PySide6 vem de outro enum, só o nome bate: o player ficava mudo."""
        sent = bytearray()

        class Sink(QObject):
            def __init__(self, _device, _format, parent) -> None:
                super().__init__(parent)
                self.began = time.monotonic()

            def setBufferSize(self, _size) -> None: ...  # noqa: N802
            def stop(self) -> None: ...
            def start(self):
                return MagicMock(write=lambda data: sent.extend(data) or len(data))

            def error(self):
                return Enum("Error", "NoError OpenError").NoError

            def bytesFree(self) -> int:  # noqa: N802
                return max(0, int((time.monotonic() - self.began + 0.3) * 192000) - len(sent))

            def processedUSecs(self) -> int:  # noqa: N802
                return int((time.monotonic() - self.began) * 1_000_000)

        player, loop, muted = LivePlayer(), QEventLoop(), []
        player.muted.connect(lambda: muted.append(True))
        player.finished.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        with patch("baixador_ytdlp.ui.player.QAudioSink", Sink), \
                patch("baixador_ytdlp.ui.player.QMediaDevices") as devices:
            devices.defaultAudioOutput.return_value.isNull.return_value = False
            player.play(Path(FFMPEG), EditOptions(self.live, self.root / "x.mp4", fade_in=0,
                                                  fade_out=0), [Piece(5, 6)], AudioPlan(), 0)
            loop.exec()
        self.assertEqual(muted, [])
        self.assertAlmostEqual(len(sent) / 192000, 1.0, delta=0.05)
        self.assertGreater(np.abs(np.frombuffer(bytes(sent), dtype=np.int16)).max(), 3000)

    def test_miniaturas_na_ordem_pedida(self) -> None:
        worker = ThumbnailStripWorker(self.live, [30.0, 5.0], self.tc)
        thumbs = []
        worker.ready.connect(lambda moment, data: thumbs.append((moment, max(data[:300]))),
                             Qt.ConnectionType.DirectConnection)
        worker.run()
        self.assertEqual([moment for moment, _ in thumbs], [30.0, 5.0])
        self.assertGreater(thumbs[0][1], 220)

    def test_forma_de_onda_mostra_onde_a_musica_acaba(self) -> None:
        worker = WaveformWorker(self.live, self.tc)
        durations, waves = [], []
        worker.duration_ready.connect(durations.append, Qt.ConnectionType.DirectConnection)
        worker.wave_ready.connect(waves.append, Qt.ConnectionType.DirectConnection)
        worker.run()
        self.assertAlmostEqual(durations[0], 60.0, delta=0.2)
        wave = waves[-1]
        self.assertAlmostEqual(len(wave) * editor.WAVE_STEP, 60.0, delta=0.6)
        self.assertGreater(wave[40], wave[120] * 5)


if __name__ == "__main__":
    unittest.main()
