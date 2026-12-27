"""Download das DLLs CUDA sob demanda: integridade, retomada, cancelamento e volta à CPU."""
from __future__ import annotations

import hashlib
import io
import tempfile
import threading
import unittest
import zlib
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from baixador_ytdlp import cuda_runtime, runtime, transcription_server
from baixador_ytdlp.cuda_manifest import CudaFile
from baixador_ytdlp.tools import IntegrityError
from baixador_ytdlp.transcription import TranscriptionCancelled, TranscriptionOptions


class FakeServer:
    """Entrega intervalos de bytes de um "wheel" e pode derrubar a conexão no meio."""

    def __init__(self, wheel: bytes) -> None:
        self.wheel, self.ranges, self.drop_after, self.status = wheel, [], 0, 206

    def __call__(self, request, timeout=0, context=None):
        first, last = (int(v) for v in request.headers["Range"].removeprefix("bytes=").split("-"))
        self.ranges.append((first, last))
        body = self.wheel[first:last + 1]
        if self.drop_after:
            body, self.drop_after = body[:self.drop_after], 0
        response = io.BytesIO(body)
        response.status = self.status
        return response


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "cuda"
        self.content = {"nvidia/cublas/bin/a.dll": b"alfa" * 60_000,
                        "nvidia/cudnn/bin/b.dll": bytes(range(256)) * 900}
        wheel, files = b"cabecalho", []
        for path, data in self.content.items():
            packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
            packed = packer.compress(data) + packer.flush()
            files.append(CudaFile(path, "https://exemplo.invalid/w.whl", len(wheel), len(packed),
                                  len(data), hashlib.sha256(data).hexdigest()))
            wheel += packed + b"separador"
        self.files, self.server = tuple(files), FakeServer(wheel)
        for target, value in (("CUDA_DIR", self.folder), ("FILES", self.files), ("_CHUNK", 64)):
            patcher = patch.object(cuda_runtime, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, value in (("urllib.request.urlopen", self.server), ("time.sleep", Mock())):
            patcher = patch(f"baixador_ytdlp.cuda_runtime.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.status, self.progress = Mock(), Mock()

    def install(self, check=lambda: None) -> None:
        cuda_runtime.install(self.status, self.progress, check)

    def assert_installed(self) -> None:
        for path, data in self.content.items():
            self.assertEqual((cuda_runtime.install_root() / path).read_bytes(), data)
        self.assertFalse(list(self.folder.rglob("*.part")) + list(self.folder.rglob("*.new")))

    def test_baixa_somente_os_intervalos_das_dlls(self) -> None:
        old = self.folder / "0.0.0"
        old.mkdir(parents=True)
        self.install()
        self.assert_installed()
        self.assertEqual(self.server.ranges,
                         [(item.offset, item.offset + item.packed - 1) for item in self.files])
        self.assertEqual(self.progress.call_args.args, (5,))
        self.assertFalse(old.exists())
        self.install()
        self.assertEqual(len(self.server.ranges), 2)     # nada é baixado de novo

    def test_queda_de_rede_continua_de_onde_parou(self) -> None:
        self.server.drop_after = 100
        self.install()
        self.assert_installed()
        self.assertEqual(self.server.ranges[1][0], self.files[0].offset + 100)

    def test_cancelar_guarda_o_que_ja_veio(self) -> None:
        calls = []

        def check() -> None:
            calls.append(1)
            if len(calls) > 4:
                raise TranscriptionCancelled("cancelado")

        with self.assertRaises(TranscriptionCancelled):
            self.install(check)
        self.server.ranges.clear()
        self.install()
        self.assert_installed()
        self.assertGreater(self.server.ranges[0][0], self.files[0].offset)

    def test_conteudo_trocado_e_descartado(self) -> None:
        self.server.wheel = self.server.wheel.replace(b"cabecalho", b"cabecalhX", 1)
        bad = self.files[0]._replace(sha256="0" * 64)
        with patch.object(cuda_runtime, "FILES", (bad, self.files[1])), \
                self.assertRaises(IntegrityError):
            self.install()
        self.assertFalse(list(self.folder.rglob("*.dll")) + list(self.folder.rglob("*.part")))

    def test_dll_alterada_no_disco_e_reposta(self) -> None:
        self.install()
        path = cuda_runtime.install_root() / self.files[1].path
        path.write_bytes(b"outra coisa")
        cuda_runtime.discard_changed_files()
        self.assertFalse(path.exists())
        self.install()
        self.assert_installed()

    def test_servidor_sem_suporte_a_intervalo_nao_grava_nada(self) -> None:
        self.server.status = 200
        with self.assertRaisesRegex(RuntimeError, "por partes"):
            self.install()
        self.assertFalse(list(self.folder.rglob("*.dll")))

    def test_disco_cheio_avisa_antes_de_baixar(self) -> None:
        with patch.object(cuda_runtime.shutil, "disk_usage", return_value=SimpleNamespace(free=1)), \
                self.assertRaisesRegex(RuntimeError, "livres em disco"):
            self.install()
        self.assertEqual(self.server.ranges, [])


class PrepareTests(unittest.TestCase):
    @contextmanager
    def machine(self, *, windows=True, gpu=True, available=False, install=None):
        with patch.object(runtime, "IS_WINDOWS", windows), \
                patch.object(cuda_runtime, "nvidia_gpu_ready", return_value=gpu), \
                patch.object(cuda_runtime, "discard_changed_files"), \
                patch.object(runtime, "embedded_cuda_available", return_value=available), \
                patch.object(runtime, "prepare_embedded_cuda", return_value=None) as prepare, \
                patch.object(cuda_runtime, "install", side_effect=install) as download:
            yield download, prepare

    def prepare(self, **options) -> str:
        opts = TranscriptionOptions(Path("a.mp4"), Path("a.srt"), **options)
        return transcription_server._prepare_cuda(opts, Mock(), Mock(), Mock())

    def test_so_baixa_com_placa_nvidia_e_sem_as_dlls(self) -> None:
        for windows, gpu, available, wanted in ((True, True, False, True), (True, True, True, False),
                                                (True, False, False, False), (False, True, False, False)):
            with self.subTest(windows=windows, gpu=gpu, available=available), \
                    self.machine(windows=windows, gpu=gpu, available=available) as (download, _):
                self.assertEqual(self.prepare(), "")
                self.assertEqual(download.called, wanted)

    def test_opcao_desligada_ou_falha_usa_a_cpu(self) -> None:
        with self.machine() as (download, prepare):
            self.assertIn("desligado", self.prepare(download_cuda=False))
            download.assert_not_called()
            prepare.assert_not_called()
        with self.machine(install=OSError("sem rede")), \
                patch.object(transcription_server, "report_exception"):
            self.assertIn("sem rede", self.prepare())

    def test_cancelamento_nao_vira_cpu(self) -> None:
        with self.machine(install=TranscriptionCancelled("cancelado")), \
                self.assertRaises(TranscriptionCancelled):
            self.prepare()

    def test_interrupcao_respeita_pausa_e_cancelamento(self) -> None:
        cancel, pause = threading.Event(), threading.Event()
        check = transcription_server._interrupt_check(cancel, pause)
        check()
        pause.set()
        threading.Timer(0.1, cancel.set).start()
        with self.assertRaises(TranscriptionCancelled):
            check()


class ServerRetryTests(unittest.TestCase):
    def test_fila_volta_para_a_gpu_quando_o_download_da_certo(self) -> None:
        """Sem rede no primeiro item, o segundo tenta de novo e recria o motor."""
        import queue

        commands, events = queue.Queue(), queue.Queue()
        opts = TranscriptionOptions(Path("a.mp4"), Path("a.srt"))
        with patch.object(transcription_server, "install_diagnostics"), \
                patch.object(transcription_server, "_prepare_cuda",
                             side_effect=["sem rede", "sem rede", ""]) as prepare, \
                patch.object(transcription_server, "Transcriber") as engine:
            server = threading.Thread(target=transcription_server.transcription_server_main,
                                      args=(None, commands, events))
            server.start()
            for job in range(1, 5):
                commands.put(("run", job, opts))
                while events.get(timeout=5)[1] != "finished":
                    pass
            commands.put(("shutdown",))
            server.join(5)
        self.assertEqual(prepare.call_count, 3)
        self.assertEqual([call.kwargs["force_cpu"] for call in engine.call_args_list], [True, False])


if __name__ == "__main__":
    unittest.main()
