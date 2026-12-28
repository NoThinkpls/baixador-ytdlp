"""Editar vídeo: início, fim, trechos tirados do meio, fades e som, num só arquivo.

A extensão de saída decide se sai o vídeo ou só o áudio.

Tudo aqui é cálculo puro (tempos e linhas de comando); quem executa é o ``EditWorker``.
Cada pedaço mantido entra como uma entrada própria do FFmpeg com ``-ss`` antes do ``-i``:
numa live de 3 horas ele pula direto para o trecho que interessa em vez de decodificar tudo o que vem antes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .gpu import UPLOAD_FILTER, backend_of, device_args, quality_args
from .media_tools import (COMPRESS_CRF, EVEN_SIZE_FILTER, INPUT_PROTOCOLS, TIME_RE, MediaToolError,
                          _ffmpeg_path, available_destination, time_seconds)

LEVELS = ("-14", "-16", "-23", "off")
COMPRESSORS = ("off", "light", "medium", "strong", "custom")
JOINTS = ("cut", "dip")
CODECS = ("h264", "hevc", "av1")
QUALITIES = ("high", "balanced", "small")
CONTAINERS = frozenset({".mp4", ".mkv", ".mov"})
AUDIO_CONTAINERS = frozenset({".mp3", ".m4a", ".opus", ".flac", ".wav"})
LOSSLESS_AUDIO = frozenset({".flac", ".wav"})

MAX_REMOVED = 40
MAX_FADE = 10.0
MIN_PIECE = 0.1          # sobra menor que isto entre dois trechos tirados some junto
DIP_SECONDS = 0.35       # cada lado da emenda com escurecida rápida
CLICK_SECONDS = 0.02     # rampa que evita estalo no corte seco
PEAK_LIMIT = 0.84        # -1,5 dBFS
SILENCE_LUFS = -60.0     # abaixo disto não há o que nivelar (o ebur128 devolve -70)
MAX_GAIN = 30.0
GAIN_LIMIT = 24.0        # curso do controle de volume, para cima e para baixo
AUDIO_KBPS = 256
AUDIO_ONLY_KBPS = {"high": 256, "balanced": 160, "small": 96}     # MP3 e M4A
OPUS_ONLY_KBPS = {"high": 160, "balanced": 96, "small": 64}

# O compressor só age acima do limiar, e o som de uma live pode chegar em -35 ou em -12 LUFS.
# Por isso o áudio vai primeiro para um nível conhecido; sem isso "médio" não faria nada numa
# gravação baixa e esmagaria uma alta.
COMPRESSOR_INPUT_LUFS = -20.0


@dataclass(frozen=True)
class Compressor:
    threshold: float         # dB
    ratio: float
    attack: float            # ms
    release: float           # ms
    knee: float = 6.0

    def filter(self) -> str:
        return (f"acompressor=threshold={self.threshold:g}dB:ratio={self.ratio:g}:"
                f"attack={self.attack:g}:release={self.release:g}:knee={self.knee:g}")


COMPRESSOR_PRESETS = {
    "light": Compressor(-20, 2, 15, 250),
    "medium": Compressor(-24, 3, 10, 200),
    "strong": Compressor(-28, 5, 5, 150, knee=4),
}

PREVIEW_EDGE = 6.0       # segundos do começo e do fim na conferência
PREVIEW_JOINT = 4.0      # segundos antes e depois de cada emenda
WATCH_SECONDS = 20.0     # "Assistir daqui"


class EditError(MediaToolError):
    """Erro de tempo ou de opção, mostrado na página Editar."""


@dataclass(frozen=True)
class EditOptions:
    source: Path
    destination: Path
    start: float = 0.0
    end: float = 0.0                 # 0 = até o fim do arquivo
    removed: tuple[tuple[float, float], ...] = ()
    fade_in: float = 1.5
    fade_out: float = 2.0
    joint: str = "cut"               # cut | dip (escurece rápido entre os pedaços)
    leveling: str = "-14"            # LUFS, ou "off" para manter o volume do original
    compressor: str = "off"          # um dos prontos, "custom" ou "off"
    custom: Compressor = Compressor(-30, 3, 10, 200)     # limiar no volume do original
    gain: float = 0.0                # dB somados ao volume final, à mão
    video_codec: str = "h264"
    use_gpu: bool = True
    quality: str = "high"

    @property
    def audio_only(self) -> bool:
        return self.destination.suffix.casefold() in AUDIO_CONTAINERS


@dataclass(frozen=True)
class Piece:
    """Pedaço mantido. ``joint_*`` marca o lado que encosta num trecho tirado do meio."""
    start: float
    end: float
    joint_in: bool = False
    joint_out: bool = False

    @property
    def length(self) -> float:
        return self.end - self.start


def parse_moment(value: str) -> float:
    """``mm:ss``, ``hh:mm:ss`` ou segundos; aceita a vírgula decimal do teclado brasileiro."""
    text = value.strip().replace(",", ".")
    if not text or not TIME_RE.match(text):
        raise EditError("Use mm:ss ou hh:mm:ss para marcar os tempos.")
    return time_seconds(text)


def validate(options: EditOptions) -> None:
    if options.destination.suffix.casefold() not in CONTAINERS | AUDIO_CONTAINERS:
        raise EditError("Use .mp4, .mkv ou .mov para vídeo; .mp3, .m4a, .opus, .flac ou .wav "
                        "para só o áudio.")
    if options.video_codec == "av1" and options.destination.suffix.casefold() == ".mov":
        raise EditError("MOV não aceita AV1; use MP4 ou MKV, ou troque o codec.")
    for value, allowed in ((options.leveling, LEVELS), (options.compressor, COMPRESSORS),
                           (options.joint, JOINTS), (options.video_codec, CODECS),
                           (options.quality, QUALITIES)):
        if value not in allowed:
            raise EditError("Opção de corte desconhecida.")
    custom = options.custom
    if not (abs(options.gain) <= GAIN_LIMIT and -60 <= custom.threshold <= 0
            and 1 <= custom.ratio <= 20 and 0.1 <= custom.attack <= 2000
            and 1 <= custom.release <= 9000):
        raise EditError("Ajuste de som fora do limite.")
    if not (0 <= options.fade_in <= MAX_FADE and 0 <= options.fade_out <= MAX_FADE):
        raise EditError(f"O fade pode ter até {MAX_FADE:.0f} segundos.")
    if len(options.removed) > MAX_REMOVED:
        raise EditError(f"Dá para tirar até {MAX_REMOVED} trechos do meio.")
    if options.source.resolve() == options.destination.resolve():
        raise EditError("Escolha outro nome de saída para preservar o arquivo original.")


def kept_pieces(options: EditOptions, duration: float) -> list[Piece]:
    """Pedaços que ficam, em ordem. Trechos tirados podem se sobrepor ou passar das pontas."""
    if duration <= 0:
        raise EditError("Não foi possível ler a duração do vídeo.")
    start, end = max(0.0, options.start), options.end or duration
    if start >= duration:
        raise EditError("O começo escolhido passa do fim do vídeo.")
    end = min(end, duration)
    if end <= start:
        raise EditError("O fim escolhido precisa ser posterior ao começo.")
    spans: list[tuple[float, float]] = []
    cursor = start
    for first, last in sorted(options.removed):
        if last <= first:
            raise EditError("O fim de cada trecho tirado precisa ser posterior ao início.")
        if last <= cursor or first >= end:
            continue
        if first - cursor >= MIN_PIECE:
            spans.append((cursor, first))
        cursor = max(cursor, last)
    if end - cursor >= MIN_PIECE:
        spans.append((cursor, end))
    if not spans:
        raise EditError("Os trechos tirados cobrem o vídeo inteiro.")
    return [Piece(first, last, joint_in=index > 0, joint_out=index < len(spans) - 1)
            for index, (first, last) in enumerate(spans)]


def total_length(pieces: list[Piece]) -> float:
    return sum(piece.length for piece in pieces)


def preview_pieces(pieces: list[Piece]) -> list[Piece]:
    """Só o começo, a volta de cada emenda e o fim, para conferir sem ver o vídeo todo."""
    result: list[Piece] = []
    for index, piece in enumerate(pieces):
        head = PREVIEW_EDGE if index == 0 else PREVIEW_JOINT
        tail = PREVIEW_EDGE if index == len(pieces) - 1 else PREVIEW_JOINT
        if piece.length <= head + tail + 1:
            result.append(piece)
            continue
        result += [Piece(piece.start, piece.start + head, joint_in=piece.joint_in),
                   Piece(piece.end - tail, piece.end, joint_out=piece.joint_out)]
    return result


# --------------------------------------------------------------------------- som

@dataclass(frozen=True)
class AudioPlan:
    pre_gain: float = 0.0        # leva ao nível em que o compressor foi calibrado
    compressor: Compressor | None = None
    post_gain: float = 0.0       # leva ao volume final
    limit: bool = False          # segura os picos que o ganho empurraria para cima

    def filters(self) -> list[str]:
        chain = []
        if self.compressor is not None:
            if abs(self.pre_gain) >= 0.05:
                chain.append(f"volume={self.pre_gain:.2f}dB")
            chain.append(self.compressor.filter())
        if abs(self.post_gain) >= 0.05:
            chain.append(f"volume={self.post_gain:.2f}dB")
        if self.limit:
            # level=0: sem isto o alimiter reaplica o ganho sozinho e desfaz o volume alvo.
            chain.append(f"alimiter=limit={PEAK_LIMIT}:attack=5:release=80:level=0")
        return chain


def _gain(target: float, measured: float | None) -> float:
    if measured is None or measured <= SILENCE_LUFS:
        return 0.0
    return max(-MAX_GAIN, min(MAX_GAIN, target - measured))


def wants_audio_work(options: EditOptions) -> bool:
    return needs_measure(options) or options.gain != 0


def needs_measure(options: EditOptions) -> bool:
    """Só o volume à mão, sem nivelar nem comprimir, dispensa ler o som antes."""
    return options.leveling != "off" or options.compressor != "off"


def compressor_plan(options: EditOptions, original: float | None) -> AudioPlan:
    """Primeira passada pronta: ganho de entrada e compressor (falta medir o resultado)."""
    if options.compressor == "off":
        return AudioPlan()
    if options.compressor == "custom":
        # O limiar é o que a pessoa viu no medidor do original: nada muda antes dele.
        return AudioPlan(compressor=options.custom)
    return AudioPlan(pre_gain=_gain(COMPRESSOR_INPUT_LUFS, original),
                     compressor=COMPRESSOR_PRESETS[options.compressor])


def final_plan(options: EditOptions, plan: AudioPlan, original: float | None,
               measured: float | None) -> AudioPlan:
    """Volume final: o alvo escolhido ou, com "manter", o mesmo volume que o som já tinha.

    O volume à mão soma por cima; o limitador vem depois e segura os picos.
    """
    target = original if options.leveling == "off" else float(options.leveling)
    if target is None:
        return replace(plan, post_gain=options.gain, limit=True)
    return replace(plan, post_gain=_gain(target, measured) + options.gain, limit=True)


def parse_loudness(lines: list[str]) -> float | None:
    """Volume integrado (LUFS) do resumo do ``ebur128``; ``None`` se não foi medido."""
    for line in reversed(lines):
        match = re.match(r"\s*I:\s+(-?\d+(?:\.\d+)?)\s+LUFS", line)
        if match:
            return float(match.group(1))
    return None


# ------------------------------------------------------- volume ao longo do vídeo
LOUDNESS_STEP = 0.1      # o ebur128 dá um valor (janela de 400 ms) a cada 100 ms


def loudness_of(levels: np.ndarray) -> float | None:
    """Volume integrado (ITU-R BS.1770) a partir dos blocos de 400 ms, com as duas travas."""
    loud = levels[np.isfinite(levels) & (levels > -70.0)]
    if not len(loud):
        return None
    power = 10 ** (loud / 10)
    gated = power[loud > 10 * np.log10(power.mean()) - 10.0]
    return float(10 * np.log10(gated.mean())) if len(gated) else None


def kept_levels(levels: np.ndarray, pieces: list[Piece]) -> np.ndarray:
    """Só os blocos dos pedaços mantidos (o que saiu não pode puxar a média).

    Cada valor cobre os 400 ms anteriores a ele: os três primeiros de um pedaço ainda teriam
    som de antes do corte.
    """
    parts = [levels[round(piece.start / LOUDNESS_STEP) + 3:round(piece.end / LOUDNESS_STEP)]
             for piece in pieces]
    return np.concatenate(parts) if parts else levels[:0]


def apply_plan(levels: np.ndarray, plan: AudioPlan) -> np.ndarray:
    """Volume estimado depois do compressor e do ganho, bloco a bloco."""
    result = levels
    if plan.compressor is not None:
        threshold, ratio = plan.compressor.threshold, plan.compressor.ratio
        result = levels + plan.pre_gain
        result = np.where(result > threshold, threshold + (result - threshold) / ratio, result)
    return result + plan.post_gain


def estimated_plan(options: EditOptions, levels: np.ndarray, pieces: list[Piece],
                   correction: float = 0.0) -> AudioPlan:
    """O mesmo plano do arquivo final, na hora e sem ler o vídeo de novo.

    O volume original é exato; o efeito do compressor é estimado pela curva dele, e
    ``correction`` é o quanto a estimativa errou numa amostra real (ver ``sample_pieces``).
    """
    if not wants_audio_work(options):
        return AudioPlan()
    kept = kept_levels(levels, pieces)
    original = loudness_of(kept)
    plan = compressor_plan(options, original)
    measured = loudness_of(apply_plan(kept, plan))
    return final_plan(options, plan, original,
                      None if measured is None else measured + correction)


SAMPLE_WINDOWS = 8
SAMPLE_SECONDS = 8.0


def sample_pieces(pieces: list[Piece]) -> list[Piece]:
    """Até 8 janelas de 8 s espalhadas: medem o compressor em 1 ou 2 s, não no vídeo inteiro."""
    total = total_length(pieces)
    if total <= SAMPLE_WINDOWS * SAMPLE_SECONDS:
        return [Piece(piece.start, piece.end) for piece in pieces]
    result = []
    for index in range(SAMPLE_WINDOWS):
        moment = edited_to_source(pieces, total * (index + 0.5) / SAMPLE_WINDOWS)
        piece = next(item for item in pieces if item.start <= moment <= item.end)
        start = max(piece.start, min(moment, piece.end - SAMPLE_SECONDS))
        result.append(Piece(start, min(piece.end, start + SAMPLE_SECONDS)))
    return result


# ------------------------------------------------------------------------ comandos

def _inputs(source: Path, pieces: list[Piece]) -> list[str]:
    args: list[str] = []
    for piece in pieces:
        args += ["-ss", f"{piece.start:.3f}", "-t", f"{piece.length:.3f}",
                 *INPUT_PROTOCOLS, "-i", _ffmpeg_path(source)]
    return args


def _fades(kind: str, length: float, before: float, after: float) -> list[str]:
    """``fade``/``afade`` nas duas pontas; num pedaço curto os dois dividem o espaço."""
    before, after = min(before, length / 2), min(after, length / 2)
    result = []
    if before > 0:
        result.append(f"{kind}=t=in:st=0:d={before:.3f}")
    if after > 0:
        result.append(f"{kind}=t=out:st={length - after:.3f}:d={after:.3f}")
    return result


def _audio_graph(pieces: list[Piece], joint: str) -> list[str]:
    parts = []
    ramp = DIP_SECONDS if joint == "dip" else CLICK_SECONDS
    for index, piece in enumerate(pieces):
        # async=1: buracos no som da live viram silêncio em vez de adiantar o resto da fala.
        chain = ["aresample=48000:async=1:first_pts=0",
                 "aformat=sample_fmts=fltp:channel_layouts=stereo"]
        chain += _fades("afade", piece.length, ramp if index else 0.0,
                        ramp if index < len(pieces) - 1 else 0.0)
        parts.append(f"[{index}:a:0]{','.join(chain)}[a{index}]")
    return parts


def loudness_command(ffmpeg: Path, source: Path, pieces: list[Piece], plan: AudioPlan,
                     joint: str = "cut") -> list[str]:
    """Mede só o som dos pedaços mantidos (o que saiu não pode puxar a média)."""
    joined = "".join(f"[a{index}]" for index in range(len(pieces)))
    chain = ",".join([f"concat=n={len(pieces)}:v=0:a=1", *plan.filters(),
                      "ebur128=framelog=verbose"])
    graph = ";".join([*_audio_graph(pieces, joint), f"{joined}{chain}[out]"])
    return [str(ffmpeg), "-hide_banner", "-nostdin", *_inputs(source, pieces),
            "-filter_complex", graph, "-map", "[out]", "-progress", "pipe:1", "-nostats",
            "-f", "null", "-"]


def _video_encoder_args(options: EditOptions, encoder: str) -> list[str]:
    crf = COMPRESS_CRF[options.video_codec][options.quality]
    if encoder:
        args = ["-c:v", encoder]
        if backend_of(encoder) == "nvenc":
            args += ["-preset", "p5"]
        args += quality_args(encoder, crf)
    elif options.video_codec == "h264":
        args = ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf)]
    elif options.video_codec == "hevc":
        args = ["-c:v", "libx265", "-preset", "medium", "-crf", str(crf)]
    else:
        args = ["-c:v", "libsvtav1", "-preset", "8", "-crf", str(crf)]
    if options.video_codec == "hevc" and options.destination.suffix.casefold() != ".mkv":
        args += ["-tag:v", "hvc1"]   # sem isto QuickTime e iPhone não abrem H.265 em MP4
    return args


def _audio_encoder_args(options: EditOptions) -> list[str]:
    suffix = options.destination.suffix.casefold()
    if suffix == ".wav":
        return ["-c:a", "pcm_s16le", "-rf64", "auto"]    # acima de 4 GB o WAV comum não abre
    if suffix == ".flac":
        return ["-c:a", "flac", "-sample_fmt", "s16"]    # sem isto sairia em 24 bits, bem maior
    if suffix == ".opus":
        return ["-c:a", "libopus", "-b:a", f"{OPUS_ONLY_KBPS[options.quality]}k"]
    codec = "libmp3lame" if suffix == ".mp3" else "aac"
    return ["-c:a", codec, "-b:a", f"{AUDIO_ONLY_KBPS[options.quality]}k"]


def _render_audio(ffmpeg: Path, options: EditOptions, pieces: list[Piece],
                  plan: AudioPlan) -> list[str]:
    """Só o som, com os mesmos cortes, volume, compressor e fades do vídeo."""
    joined = "".join(f"[a{index}]" for index in range(len(pieces)))
    chain = [f"concat=n={len(pieces)}:v=0:a=1", *plan.filters(),
             *_fades("afade", total_length(pieces), options.fade_in, options.fade_out)]
    graph = ";".join([*_audio_graph(pieces, options.joint), f"{joined}{','.join(chain)}[a]"])
    command = [str(ffmpeg), "-hide_banner", "-nostdin", "-n", *_inputs(options.source, pieces),
               "-filter_complex", graph, "-map", "[a]", "-map_chapters", "-1",
               *_audio_encoder_args(options), "-ar", "48000"]
    if options.destination.suffix.casefold() == ".m4a":
        command += ["-movflags", "+faststart"]
    return [*command, "-progress", "pipe:1", "-nostats", _ffmpeg_path(options.destination)]


def render_command(ffmpeg: Path, options: EditOptions, pieces: list[Piece], plan: AudioPlan,
                   *, video_encoder: str = "", preview: bool = False) -> list[str]:
    """Monta o arquivo final. ``preview`` gera uma versão pequena e rápida, sempre na CPU."""
    if options.audio_only:
        return _render_audio(ffmpeg, options, pieces, plan)
    length = total_length(pieces)
    dip = DIP_SECONDS if options.joint == "dip" else 0.0
    parts = []
    for index, piece in enumerate(pieces):
        chain = _fades("fade", piece.length, dip if piece.joint_in else 0.0,
                       dip if piece.joint_out else 0.0)
        parts.append(f"[{index}:v:0]{','.join(chain or ['null'])}[v{index}]")
    parts += _audio_graph(pieces, options.joint)
    joined = "".join(f"[v{index}][a{index}]" for index in range(len(pieces)))
    parts.append(f"{joined}concat=n={len(pieces)}:v=1:a=1[vc][ac]")

    vaapi = backend_of(video_encoder) == "vaapi"
    video = [*_fades("fade", length, options.fade_in, options.fade_out),
             "scale=-2:480" if preview else EVEN_SIZE_FILTER,
             UPLOAD_FILTER if vaapi else "format=yuv420p"]
    # O fade do som vem depois do nivelamento: antes, o limitador e o compressor o achatariam.
    audio = [*plan.filters(), *_fades("afade", length, options.fade_in, options.fade_out)]
    parts += [f"[vc]{','.join(video)}[v]", f"[ac]{','.join(audio or ['anull'])}[a]"]

    encoder = (["-c:v", "libx264", "-preset", "ultrafast", "-crf", "27"] if preview
               else _video_encoder_args(options, video_encoder))
    command = [str(ffmpeg), "-hide_banner", "-nostdin", "-n",
               *(device_args(video_encoder) if video_encoder else []),
               *_inputs(options.source, pieces),
               "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
               # Os capítulos da live apontariam para tempos que não existem mais.
               "-map_chapters", "-1", *encoder,
               "-c:a", "aac", "-b:a", "128k" if preview else f"{AUDIO_KBPS}k", "-ar", "48000"]
    if options.destination.suffix.casefold() in {".mp4", ".mov"}:
        command += ["-movflags", "+faststart"]
    return [*command, "-progress", "pipe:1", "-nostats", _ffmpeg_path(options.destination)]


def default_destination(source: Path, suffix: str = ".mp4") -> Path:
    return available_destination(source.with_name(f"{source.stem}_editado{suffix}"))


# --------------------------------------------------------------------- forma de onda
WAVE_RATE = 8000
WAVE_STEP = 0.25         # segundos por ponto: 3 horas = 43 mil pontos


def wave_command(ffmpeg: Path, source: Path) -> list[str]:
    """Som em mono na saída padrão e o volume (``M:`` do ebur128) na saída de erros."""
    graph = ("[0:a:0]asplit[w][l];[l]ebur128=metadata=1:framelog=quiet,"
             "ametadata=mode=print:key=lavfi.r128.M:file=pipe\\\\:2,anullsink")
    return [str(ffmpeg), "-v", "error", "-nostdin", *INPUT_PROTOCOLS, "-i", _ffmpeg_path(source),
            "-filter_complex", graph, "-map", "[w]", "-ac", "1", "-ar", str(WAVE_RATE),
            "-f", "s16le", "pipe:1"]


# ------------------------------------------------------------------ player ao vivo
LIVE_SIZE = (640, 360)
LIVE_SIZES = (LIVE_SIZE, (960, 540), (1280, 720))   # conforme o tamanho do player na tela
LIVE_FPS = 30
LIVE_RATE = 48000
MAX_LIVE_PIECES = 6      # cada pedaço abre o arquivo; o player emenda o resto depois


def edited_to_source(pieces: list[Piece], moment: float) -> float:
    """Segundo do vídeo final → segundo do original (para o cursor da linha do tempo)."""
    for piece in pieces:
        if moment < piece.length:
            return piece.start + max(0.0, moment)
        moment -= piece.length
    return pieces[-1].end


def source_to_edited(pieces: list[Piece], moment: float) -> float:
    """Segundo do original → do vídeo final; num trecho que sai, o começo do próximo pedaço."""
    passed = 0.0
    for piece in pieces:
        if moment < piece.end:
            return passed + max(0.0, moment - piece.start)
        passed += piece.length
    return passed


def pieces_from(pieces: list[Piece], moment: float) -> list[Piece]:
    """O que falta tocar a partir de ``moment`` (em segundos do vídeo final)."""
    result: list[Piece] = []
    for piece in pieces:
        if moment >= piece.length:
            moment -= piece.length
            continue
        # Entrando no meio do pedaço, a escurecida da emenda anterior já passou.
        result.append(replace(piece, start=piece.start + moment,
                              joint_in=piece.joint_in and moment <= 0))
        moment = 0.0
    return result[:MAX_LIVE_PIECES]


def live_commands(ffmpeg: Path, options: EditOptions, pieces: list[Piece], plan: AudioPlan,
                  offset: float, total: float,
                  size: tuple[int, int] = LIVE_SIZE) -> tuple[list[str], list[str]]:
    """Dois FFmpeg (imagem e som crus) com os mesmos filtros do arquivo final.

    ``offset`` é onde ``pieces`` começa dentro do vídeo final: os fades são contados pelo vídeo
    inteiro, então tocar do meio não refaz o fade in.
    """
    width, height = size
    dip = DIP_SECONDS if options.joint == "dip" else 0.0
    count = len(pieces)
    small = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
             f"pad={width}:{height}:-1:-1,setsar=1")
    parts = []
    for index, piece in enumerate(pieces):
        chain = [small, *_fades("fade", piece.length, dip if piece.joint_in else 0.0,
                                dip if piece.joint_out else 0.0)]
        parts.append(f"[{index}:v:0]{','.join(chain)}[v{index}]")
    joined = "".join(f"[v{index}]" for index in range(count))
    fades = _fades("fade", total, options.fade_in, options.fade_out)
    chain = [f"concat=n={count}:v=1:a=0", f"fps={LIVE_FPS}", f"setpts=PTS+{offset:.3f}/TB", *fades,
             f"setpts=PTS-{offset:.3f}/TB"]
    parts.append(f"{joined}{','.join(chain)}[v]")
    base = [str(ffmpeg), "-v", "error", "-nostdin", *_inputs(options.source, pieces),
            "-filter_complex"]
    video = [*base, ";".join(parts), "-map", "[v]", "-pix_fmt", "rgb24", "-f", "rawvideo",
             "pipe:1"]
    joined = "".join(f"[a{index}]" for index in range(count))
    chain = [f"concat=n={count}:v=0:a=1", *plan.filters(),
             f"asetpts=PTS+{offset:.3f}/TB",
             *_fades("afade", total, options.fade_in, options.fade_out),
             f"asetpts=PTS-{offset:.3f}/TB"]
    graph = ";".join([*_audio_graph(pieces, options.joint), f"{joined}{','.join(chain)}[a]"])
    audio = [*base, graph, "-map", "[a]", "-ar", str(LIVE_RATE), "-ac", "2", "-f", "s16le",
             "pipe:1"]
    return video, audio


THUMB_SIZE = (96, 54)


def thumb_command(ffmpeg: Path, source: Path, moment: float) -> list[str]:
    width, height = THUMB_SIZE
    return [str(ffmpeg), "-v", "error", "-nostdin", "-ss", f"{moment:.3f}", "-noaccurate_seek",
            *INPUT_PROTOCOLS, "-i", _ffmpeg_path(source), "-an", "-frames:v", "1", "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
