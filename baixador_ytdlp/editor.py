"""Editar vídeo: início, fim, trechos tirados do meio, fades e som, num só arquivo.

Tudo aqui é cálculo puro (tempos e linhas de comando); quem executa é o ``EditWorker``.
Cada pedaço mantido entra como uma entrada própria do FFmpeg com ``-ss`` antes do ``-i``:
numa live de 3 horas ele pula direto para o trecho que interessa em vez de decodificar tudo o que vem antes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from .gpu import UPLOAD_FILTER, backend_of, device_args, quality_args
from .media_tools import (COMPRESS_CRF, EVEN_SIZE_FILTER, INPUT_PROTOCOLS, TIME_RE, MediaToolError,
                          _ffmpeg_path, available_destination, time_seconds)

LEVELS = ("-14", "-16", "-23", "off")
COMPRESSORS = ("off", "light", "medium", "strong")
JOINTS = ("cut", "dip")
CODECS = ("h264", "hevc", "av1")
QUALITIES = ("high", "balanced", "small")
CONTAINERS = frozenset({".mp4", ".mkv", ".mov"})

MAX_REMOVED = 40
MAX_FADE = 10.0
MIN_PIECE = 0.1          # sobra menor que isto entre dois trechos tirados some junto
DIP_SECONDS = 0.35       # cada lado da emenda com escurecida rápida
CLICK_SECONDS = 0.02     # rampa que evita estalo no corte seco
PEAK_LIMIT = 0.84        # -1,5 dBFS
SILENCE_LUFS = -60.0     # abaixo disto não há o que nivelar (o ebur128 devolve -70)
MAX_GAIN = 30.0
AUDIO_KBPS = 256

# O compressor só age acima do limiar, e o som de uma live pode chegar em -35 ou em -12 LUFS.
# Por isso o áudio vai primeiro para um nível conhecido; sem isso "médio" não faria nada numa
# gravação baixa e esmagaria uma alta.
COMPRESSOR_INPUT_LUFS = -20.0
COMPRESSOR_FILTERS = {
    "light": "acompressor=threshold=-20dB:ratio=2:attack=15:release=250:knee=6",
    "medium": "acompressor=threshold=-24dB:ratio=3:attack=10:release=200:knee=6",
    "strong": "acompressor=threshold=-28dB:ratio=5:attack=5:release=150:knee=4",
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
    compressor: str = "off"
    video_codec: str = "h264"
    use_gpu: bool = True
    quality: str = "high"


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
    if options.destination.suffix.casefold() not in CONTAINERS:
        raise EditError("Use .mp4, .mkv ou .mov como extensão de saída.")
    if options.video_codec == "av1" and options.destination.suffix.casefold() == ".mov":
        raise EditError("MOV não aceita AV1; use MP4 ou MKV, ou troque o codec.")
    for value, allowed in ((options.leveling, LEVELS), (options.compressor, COMPRESSORS),
                           (options.joint, JOINTS), (options.video_codec, CODECS),
                           (options.quality, QUALITIES)):
        if value not in allowed:
            raise EditError("Opção de corte desconhecida.")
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
    compressor: str = "off"
    post_gain: float = 0.0       # leva ao volume final
    limit: bool = False          # segura os picos que o ganho empurraria para cima

    def filters(self) -> list[str]:
        chain = []
        if self.compressor != "off":
            chain += [f"volume={self.pre_gain:.2f}dB", COMPRESSOR_FILTERS[self.compressor]]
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
    return options.leveling != "off" or options.compressor != "off"


def compressor_plan(options: EditOptions, original: float | None) -> AudioPlan:
    """Primeira passada pronta: ganho de entrada e compressor (falta medir o resultado)."""
    if options.compressor == "off":
        return AudioPlan()
    return AudioPlan(pre_gain=_gain(COMPRESSOR_INPUT_LUFS, original),
                     compressor=options.compressor)


def final_plan(options: EditOptions, plan: AudioPlan, original: float | None,
               measured: float | None) -> AudioPlan:
    """Volume final: o alvo escolhido ou, com "manter", o mesmo volume que o som já tinha."""
    target = original if options.leveling == "off" else float(options.leveling)
    if target is None:
        return replace(plan, limit=True)
    return replace(plan, post_gain=_gain(target, measured), limit=True)


def parse_loudness(lines: list[str]) -> float | None:
    """Volume integrado (LUFS) do resumo do ``ebur128``; ``None`` se não foi medido."""
    for line in reversed(lines):
        match = re.match(r"\s*I:\s+(-?\d+(?:\.\d+)?)\s+LUFS", line)
        if match:
            return float(match.group(1))
    return None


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


def render_command(ffmpeg: Path, options: EditOptions, pieces: list[Piece], plan: AudioPlan,
                   *, video_encoder: str = "", preview: bool = False) -> list[str]:
    """Monta o arquivo final. ``preview`` gera uma versão pequena e rápida, sempre na CPU."""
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


def default_destination(source: Path) -> Path:
    return available_destination(source.with_name(f"{source.stem}_editado.mp4"))


# --------------------------------------------------------------------- forma de onda
WAVE_RATE = 8000
WAVE_STEP = 0.25         # segundos por ponto: 3 horas = 43 mil pontos


def wave_command(ffmpeg: Path, source: Path) -> list[str]:
    return [str(ffmpeg), "-v", "error", "-nostdin", *INPUT_PROTOCOLS, "-i", _ffmpeg_path(source),
            "-vn", "-sn", "-dn", "-map", "0:a:0", "-ac", "1", "-ar", str(WAVE_RATE),
            "-f", "s16le", "pipe:1"]
