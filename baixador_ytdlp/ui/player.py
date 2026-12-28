"""Player da página Editar: toca o vídeo já com os cortes, os fades e o som ajustado.

Quem decodifica e filtra é o FFmpeg do próprio app, com os mesmos filtros do arquivo final; aqui
só entram a sincronia e a saída de som. Imagem e som vêm de dois processos, cada um com o seu
pipe: num só, o app teria de esvaziar as duas saídas no ritmo certo para nenhuma travar a outra.
"""
from __future__ import annotations

import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QImage

from ..diagnostics import report_exception
from ..editor import (LIVE_FPS, LIVE_RATE, LIVE_SIZE, LIVE_SIZES, PEAK_LIMIT, AudioPlan,
                      EditOptions, Piece, live_commands, pieces_from, total_length)
from ..processes import popen_isolated, terminate_process_tree

try:
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    HAS_SOUND = True
except ImportError:   # pacote sem o módulo de som: a página usa o player do sistema
    HAS_SOUND = False

BYTES_PER_SECOND = LIVE_RATE * 4          # 16 bits, estéreo
AUDIO_CHUNK = BYTES_PER_SECOND // 50      # 20 ms
SINK_SECONDS = 0.3        # folga contra engasgos da interface
STALL_SECONDS = 0.5       # imagem atrasada além disto pausa o som até ela alcançar
START_FRAMES = 4
SOUND_WAIT = 1.5          # espera a placa começar; depois disto a imagem anda sozinha
START_AUDIO = 8           # pedaços de 20 ms
METER_BLOCKS = 20         # o medidor soma 400 ms, como o volume do original


def available() -> bool:
    return HAS_SOUND


class _Reader(threading.Thread):
    """Lê blocos de tamanho fixo do FFmpeg. A fila cheia segura o FFmpeg pelo próprio pipe."""

    def __init__(self, command: list[str], size: int, limit: int, partial: bool = False):
        super().__init__(name="player-leitura", daemon=True)
        self.size = size
        self.partial = partial       # aceita um último bloco incompleto (som)
        self.blocks: queue.Queue[bytes] = queue.Queue(limit)
        self.ended = False           # tudo lido (a fila ainda pode ter blocos)
        self.count = 0
        self._stopped = threading.Event()
        self.process = popen_isolated(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      stdin=subprocess.DEVNULL)
        self.start()

    def run(self) -> None:
        stream = self.process.stdout
        assert stream is not None
        try:
            while not self._stopped.is_set():
                data = stream.read(self.size)
                if len(data) == self.size or (data and self.partial):
                    self._put(data)
                if len(data) < self.size:
                    break
        except (OSError, ValueError):
            pass
        finally:
            self.ended = True
            stream.close()
            self.process.wait()

    def _put(self, data: bytes) -> None:
        while not self._stopped.is_set():
            try:
                self.blocks.put(data, timeout=0.1)
                self.count += 1
                return
            except queue.Full:
                continue

    def stop(self) -> None:
        self._stopped.set()
        terminate_process_tree(self.process)

    @property
    def drained(self) -> bool:
        return self.ended and self.blocks.empty()


def block_levels(block: bytes) -> np.ndarray:
    """Potência média e pico de cada canal (1.0 = escala cheia): [[pe, pd], [e, d]]."""
    samples = np.frombuffer(block[:len(block) // 4 * 4], dtype="<i2").astype(np.float32) / 32768
    if not len(samples):
        return np.zeros((2, 2), dtype=np.float32)
    channels = samples.reshape(-1, 2)
    return np.stack([np.mean(channels ** 2, axis=0), np.abs(channels).max(axis=0)])


def power_db(power: float) -> float:
    """Volume de um canal na escala do original (BS.1770, que soma os dois canais)."""
    return 10 * float(np.log10(max(1e-9, 2 * power))) - 0.691


def with_gain(block: bytes, gain: float) -> bytes:
    """O volume que a pessoa está arrastando, na hora; ao soltar, o FFmpeg refaz com o limitador."""
    samples = np.frombuffer(block[:len(block) // 2 * 2], dtype="<i2").astype(np.float32) * gain
    top = PEAK_LIMIT * 32767
    return np.clip(samples, -top, top).astype("<i2").tobytes()


class LivePlayer(QObject):
    """Toca ``pieces`` a partir de um segundo do vídeo final."""

    frame_ready = Signal(QImage)
    position_changed = Signal(float)      # segundo do vídeo final
    level_changed = Signal(float, float, float, float)   # dB: volume E e D, pico E e D
    state_changed = Signal(bool)          # tocando?
    finished = Signal()
    failed = Signal(str)
    muted = Signal()                      # sem saída de som: só a imagem toca

    def __init__(self, parent=None):
        super().__init__(parent)
        self._video: _Reader | None = None
        self._audio: _Reader | None = None
        self._sink = None
        self._device = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._tick)
        self._request: tuple[Path, EditOptions, list[Piece], AudioPlan] | None = None
        self._offset = 0.0
        self._length = 0.0           # quanto este trecho de processos vai tocar
        self._total = 0.0
        self._shown = -1
        self._pending = b""
        self.size: tuple[int, int] = LIVE_SIZE        # tamanho pedido pela página
        self.trim = 0.0              # dB somados na hora, enquanto o volume é arrastado
        self._size = LIVE_SIZE       # tamanho em uso
        self._largest = len(LIVE_SIZES) - 1      # cai se o computador não der conta
        self._levels: list[tuple[float, np.ndarray]] = []
        self._recent: deque[np.ndarray] = deque(maxlen=METER_BLOCKS)
        self._written = 0
        self._clock = 0.0
        self._ticked = 0.0
        self._started = False
        self._stalled = False
        self._sounding = False       # a placa já começou a tocar
        self._opened = 0.0
        self._playing = False

    # ------------------------------------------------------------------ controle
    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def position(self) -> float:
        return min(self._total, self._offset + self._clock)

    def play(self, ffmpeg: Path, options: EditOptions, pieces: list[Piece], plan: AudioPlan,
             position: float) -> None:
        self._close()
        self._request = (ffmpeg, options, pieces, plan)
        self._total = total_length(pieces)
        self._offset = position
        rest = pieces_from(pieces, position)
        if not rest:
            self._stop_state()
            self.finished.emit()
            return
        self._length = total_length(rest)
        try:
            self._size = min(self.size, LIVE_SIZES[self._largest])
            video, audio = live_commands(ffmpeg, options, rest, plan, position, self._total,
                                         self._size)
            # 1 s de imagem e 1 s de som de folga; o resto espera no pipe do FFmpeg.
            self._video = _Reader(video, self._size[0] * self._size[1] * 3, LIVE_FPS)
            self._audio = _Reader(audio, AUDIO_CHUNK, 50, partial=True)
        except OSError as exc:
            report_exception("player da edição", exc)
            self.stop()
            self.failed.emit("Não foi possível tocar este vídeo no app.")
            return
        self._opened = time.monotonic()
        self._playing = True
        self._timer.start()
        self.state_changed.emit(True)

    def stop(self) -> None:
        self._close()
        self._stop_state()

    def _stop_state(self) -> None:
        if self._playing:
            self._playing = False
            self.state_changed.emit(False)

    def _close(self) -> None:
        self._timer.stop()
        for reader in (self._video, self._audio):
            if reader is not None:
                reader.stop()
        self._video = self._audio = None
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
        self._sink = self._device = None
        self._shown, self._pending, self._levels, self._written = -1, b"", [], 0
        self._recent.clear()
        self._clock, self._started, self._stalled = 0.0, False, False
        self._sounding = False

    # --------------------------------------------------------------------- som
    def _open_sink(self) -> None:
        """Sem saída de som (nenhuma placa), a imagem toca pelo relógio do sistema."""
        if not HAS_SOUND:
            return
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            self.muted.emit()
            return
        sound = QAudioFormat()
        sound.setSampleRate(LIVE_RATE)
        sound.setChannelCount(2)
        sound.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._sink = QAudioSink(device, sound, self)
        self._sink.setBufferSize(int(BYTES_PER_SECOND * SINK_SECONDS))
        self._device = self._sink.start()
        # Pelo nome: no PySide6 6.11 o erro devolvido não é igual a ``QAudio.Error.NoError``.
        error = self._sink.error().name
        if self._device is None or error != "NoError":
            report_exception("som do player da edição", RuntimeError(error))
            self._sink.deleteLater()
            self._sink = self._device = None
            self.muted.emit()

    def _feed_audio(self) -> None:
        assert self._audio is not None
        # Sem placa de som, o consumo acompanha o relógio.
        room = (self._sink.bytesFree() if self._sink is not None
                else int((self._clock + SINK_SECONDS) * BYTES_PER_SECOND) - self._written)
        while room > 0:
            if not self._pending:
                try:
                    self._pending = self._audio.blocks.get_nowait()
                except queue.Empty:
                    return
                if self.trim:
                    self._pending = with_gain(self._pending, 10 ** (self.trim / 20))
                self._levels.append((self._written / BYTES_PER_SECOND,
                                     block_levels(self._pending)))
            piece = self._pending[:room // 4 * 4]
            if not piece:
                return
            sent = len(piece) if self._device is None else self._device.write(piece)
            if sent <= 0:
                return
            self._pending = self._pending[sent:]
            self._written += sent
            room -= sent

    def _advance(self) -> None:
        """Relógio suave: anda pelo sistema e é puxado de leve para o que a placa já tocou."""
        now = time.monotonic()
        elapsed, self._ticked = now - self._ticked, now
        if self._stalled:
            return
        if not self._sounding:
            # Algumas placas demoram a começar: a imagem sairia na frente e congelaria.
            self._sounding = (self._sink is None or self._sink.processedUSecs() > 0
                              or now - self._opened > SOUND_WAIT)
            return
        self._clock += elapsed
        if self._sink is not None:
            drift = self._sink.processedUSecs() / 1_000_000 - self._clock
            self._clock += drift if abs(drift) > 0.4 else drift * 0.05
        # O som que ainda não chegou não pode ficar para trás da imagem.
        assert self._audio is not None
        if not self._audio.drained:
            self._clock = min(self._clock, self._written / BYTES_PER_SECOND)

    # ------------------------------------------------------------------- imagem
    def _show_frame(self) -> None:
        assert self._video is not None
        wanted = int(self._clock * LIVE_FPS)
        data = None
        while self._shown < wanted:
            try:
                data = self._video.blocks.get_nowait()
            except queue.Empty:
                break
            self._shown += 1
        if data is not None:
            self._emit_frame(data)

    def _emit_frame(self, data: bytes) -> None:
        width, height = self._size
        self.frame_ready.emit(
            QImage(data, width, height, width * 3, QImage.Format.Format_RGB888).copy())

    def _check_stall(self) -> bool:
        """Vídeo pesado demais para o computador: segura o som em vez de deixar dessincronizar.

        Com o player grande, primeiro tenta uma imagem menor (``True``: recomeçou assim).
        """
        assert self._video is not None
        late = self._clock - (self._shown + 1) / LIVE_FPS
        waiting = self._video.blocks.qsize()
        if not self._stalled and late > STALL_SECONDS and not self._video.ended:
            if self._size != LIVE_SIZE and self._request is not None:
                self._largest = LIVE_SIZES.index(self._size) - 1
                self.play(*self._request, self.position)
                return True
            self._stalled = True
            if self._sink is not None:
                self._sink.suspend()
        elif self._stalled and (waiting >= LIVE_FPS // 2 or self._video.ended):
            self._stalled = False
            # O som retoma onde parou; a imagem pula o que já passou.
            if self._sink is not None:
                self._sink.resume()
        return False

    def _tick(self) -> None:
        video, audio = self._video, self._audio
        if video is None or audio is None:
            return
        if not self._started:
            ready = ((video.blocks.qsize() >= START_FRAMES or video.ended)
                     and (audio.blocks.qsize() >= START_AUDIO or audio.ended))
            if not ready:
                if time.monotonic() - self._opened > 20:
                    self._fail()
                return
            if not video.count and not audio.count:
                self._fail()
                return
            self._open_sink()
            self._started = True
            self._opened = time.monotonic()
            self._ticked = time.monotonic()
        self._feed_audio()
        self._advance()
        self._show_frame()
        if self._check_stall():
            return
        self._emit_level()
        self.position_changed.emit(self.position)
        if self._clock >= self._length - 0.02 or (
                video.drained and audio.drained and not self._pending
                and self._clock >= self._written / BYTES_PER_SECOND - 0.02):
            self._piece_ended()

    def _emit_level(self) -> None:
        changed = False
        while self._levels and self._levels[0][0] <= self._clock:
            self._recent.append(self._levels.pop(0)[1])
            changed = True
        if changed:
            power = np.mean([block[0] for block in self._recent], axis=0)
            peak = self._recent[-1][1]
            self.level_changed.emit(power_db(power[0]), power_db(power[1]), *(
                20 * float(np.log10(max(1e-4, value))) for value in peak))

    def _fail(self) -> None:
        self.stop()
        self.failed.emit("Não foi possível tocar este vídeo no app.")

    def _piece_ended(self) -> None:
        end = self._offset + self._length
        assert self._request is not None
        if end < self._total - 0.05:
            ffmpeg, options, pieces, plan = self._request   # mais de MAX_LIVE_PIECES: segue
            self.play(ffmpeg, options, pieces, plan, end)
            return
        self.position_changed.emit(self._total)
        self.stop()
        self.finished.emit()
