"""Editar vídeo: tempos, som medido e o FFmpeg de verdade gerando o arquivo."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from baixador_ytdlp import editor
from baixador_ytdlp.media_tools import media_duration
from baixador_ytdlp.editor import (AudioPlan, Piece, EditError, EditOptions, compressor_plan,
                                   final_plan, kept_pieces, parse_loudness, parse_moment,
                                   preview_pieces, render_command, total_length)
from baixador_ytdlp.tools import Toolchain
from baixador_ytdlp.workers import EditWorker, WaveformWorker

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
