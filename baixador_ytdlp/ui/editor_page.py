"""Página Editar: tira o que sobra de um vídeo longo (live, aula, palestra) e acerta o som."""
from __future__ import annotations

import contextlib
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter
from PySide6.QtWidgets import (QBoxLayout, QFileDialog, QHBoxLayout, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..clips import format_clock
from ..editor import (LOUDNESS_STEP, MAX_REMOVED, WATCH_SECONDS, WAVE_STEP, AudioPlan, EditError,
                      EditOptions, Piece, apply_plan, compressor_plan, default_destination,
                      edited_to_source, estimated_plan, kept_levels, kept_pieces, loudness_of,
                      parse_moment, sample_pieces, source_to_edited, total_length)
from ..gpu import BACKEND_NAMES, backend_of
from ..media_tools import available_destination, gpu_encoder_for
from ..workers import (CompressorSampleWorker, EditWorker, ThumbnailStripWorker,
                       WaveformWorker)
from . import icons, player, theme
from .clips_page import VIDEO_FILTER, FrameGrabber, field_time
from .components import (Button, Divider, Headline, IconButton, InsetGroup, Muted, PageHeader,
                         PrimaryButton, ProgressBar, ScrollColumn, SectionLabel, Select,
                         SettingRow, Switch, TextField, Toast)
from .i18n import tr
from .player import LivePlayer
from .timeline import Timeline

FADES = [("Sem fade", 0.0), ("0,5 segundo", 0.5), ("1 segundo", 1.0), ("1,5 segundo", 1.5),
         ("2 segundos", 2.0), ("3 segundos", 3.0), ("5 segundos", 5.0)]
JOINTS = [("Corte seco", "cut"), ("Escurecer rápido", "dip")]
LEVELS = [("-14 LUFS — YouTube e Spotify", "-14"), ("-16 LUFS — web e podcast", "-16"),
          ("-23 LUFS — TV (EBU R128)", "-23"), ("Manter o volume original", "off")]
COMPRESSORS = [("Desligado", "off"), ("Leve", "light"), ("Médio", "medium"), ("Forte", "strong")]
CODECS = [("H.264 — abre em tudo", "h264"), ("H.265 — arquivo menor", "hevc"),
          ("AV1 — o menor, mais lento", "av1")]
QUALITIES = [("Alta — recomendada", "high"), ("Equilibrada", "balanced"),
             ("Menor arquivo — perde detalhes", "small")]
STEPS = [("−1 min", -60.0), ("−10 s", -10.0), ("−1 s", -1.0), ("+1 s", 1.0), ("+10 s", 10.0),
         ("+1 min", 60.0)]
JOINT_LEAD = 3.0          # "Conferir cortes" toca a partir de 3 s antes da emenda
METER_FLOOR = -60.0


class FrameView(QWidget):
    """O vídeo: o quadro no ponto do cursor ou, tocando, a imagem do player."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QImage()
        self.playable = False        # mostra o botão de tocar por cima do quadro parado
        self.setFixedSize(QSize(480, 270))
        self.setAccessibleName(tr("Quadro do vídeo no cursor"))

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def set_playable(self, playable: bool) -> None:
        self.playable = playable
        self.setCursor(Qt.CursorShape.PointingHandCursor if playable
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def mousePressEvent(self, event):  # noqa: N802 - assinatura do Qt
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _event):  # noqa: N802 - assinatura do Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.qcolor("surface_active") if self.image.isNull() else Qt.GlobalColor.black)
        painter.drawRoundedRect(self.rect(), theme.RADIUS_SMALL, theme.RADIUS_SMALL)
        if self.image.isNull():
            painter.setPen(theme.qcolor("text_tertiary"))
            painter.setFont(theme.footnote())
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             tr("O quadro do vídeo aparece aqui"))
            return
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        painter.drawImage(QRectF((self.width() - size.width()) / 2,
                                 (self.height() - size.height()) / 2, size.width(),
                                 size.height()), self.image)
        if self.playable:
            middle = QRectF(self.rect()).center()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 140))
            painter.drawEllipse(middle, 28, 28)
            painter.drawPixmap(int(middle.x()) - 13, int(middle.y()) - 14,
                               icons.pixmap("play", "#FFFFFF", 28))


class LevelMeter(QWidget):
    """Duas barras: o volume do original e o do som ajustado, no mesmo instante."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.before = self.after = METER_FLOOR
        self.target: float | None = None
        self.setFixedHeight(56)
        self.setMinimumWidth(220)
        self.setAccessibleName(tr("Medidor de volume"))
        self.setToolTip(tr("Volume neste instante, antes e depois dos ajustes. O risco é o "
                           "volume escolhido."))

    def set_levels(self, before: float, after: float) -> None:
        # Sobe na hora e desce devagar, como num medidor de mesa de som.
        self.before = max(METER_FLOOR, before, self.before - 1.5)
        self.after = max(METER_FLOOR, after, self.after - 1.5)
        self.update()

    def clear(self) -> None:
        self.before = self.after = METER_FLOOR
        self.update()

    def set_target(self, target: float | None) -> None:
        self.target = target
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - assinatura do Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.caption())
        metrics = painter.fontMetrics()
        names = (tr("Original"), tr("Ajustado"))
        left = max(metrics.horizontalAdvance(name) for name in names) + 10
        right = self.width() - metrics.horizontalAdvance("−60 dB") - 8
        for index, (name, value) in enumerate(zip(names, (self.before, self.after), strict=True)):
            top = index * 28 + 2
            painter.setPen(theme.qcolor("text_secondary"))
            painter.drawText(QRectF(0, top, left, 22), Qt.AlignmentFlag.AlignVCenter, name)
            text = "—" if value <= METER_FLOOR else f"−{abs(value):.0f} dB"
            painter.drawText(QRectF(right + 8, top, self.width() - right - 8, 22),
                             Qt.AlignmentFlag.AlignVCenter, text)
            bar = QRectF(left, top + 5, right - left, 12)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor("field"))
            painter.drawRoundedRect(bar, 4, 4)
            share = (value - METER_FLOOR) / -METER_FLOOR
            if share > 0:
                painter.setBrush(theme.qcolor("text_tertiary" if index == 0 else "success"))
                painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * min(1, share),
                                               bar.height()), 4, 4)
            if index == 1 and self.target is not None:
                x = bar.left() + bar.width() * (self.target - METER_FLOOR) / -METER_FLOOR
                painter.fillRect(QRectF(x - 1, bar.top() - 3, 2, bar.height() + 6),
                                 theme.qcolor("warning"))


class RemovedRow(QWidget):
    """Um trecho que sai do vídeo: de, até e desfazer."""

    dropped = Signal(object)
    changed = Signal()

    def __init__(self, start: str = "", end: str = "", parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.start = TextField("de 00:42:10", self)
        self.end = TextField("até 00:43:05", self)
        for field, text, name in ((self.start, start, "Início do trecho tirado"),
                                  (self.end, end, "Fim do trecho tirado")):
            field.setFixedWidth(130)
            field.setText(text)
            field.setAccessibleName(tr(name))
            field.textChanged.connect(self.changed)
            layout.addWidget(field)
        self.length = Muted("", self, wrap=False)
        layout.addWidget(self.length, 1)
        self.drop = IconButton("trash", "Manter este trecho no vídeo", self)
        self.drop.clicked.connect(lambda: self.dropped.emit(self))
        layout.addWidget(self.drop)

    def is_filled(self) -> bool:
        return bool(self.start.text().strip() or self.end.text().strip())

    def span(self) -> tuple[float, float]:
        first, last = parse_moment(self.start.text()), parse_moment(self.end.text())
        if last <= first:
            raise EditError("O fim de cada trecho tirado precisa ser posterior ao início.")
        return first, last


class EditorPage(QWidget):
    """Marca os tempos numa linha do tempo e entrega tudo a um único ``EditWorker``."""

    taskbar_progress = Signal(float)
    operation_finished = Signal(str)
    edit_finished = Signal(str, str, str)      # arquivo, origem, nome da ferramenta (histórico)
    transcribe_requested = Signal(str)
    gpu_detection_requested = Signal()

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setObjectName("editorPage")
        self.cfg = cfg
        self.toolchain = None
        self.worker: EditWorker | None = None
        self.rows: list[RemovedRow] = []
        self.duration = 0.0
        self._loaded = ""                      # arquivo que a linha do tempo está mostrando
        self._pending: float | None = None
        self._output = ""
        self._gpu_encoders: list[str] | None = None
        self._grabber: FrameGrabber | None = None
        self._waves: list[WaveformWorker] = []   # o atual por último; os cancelados até saírem
        self._previews: tempfile.TemporaryDirectory | None = None
        self._preview_count = 0
        self._levels = np.zeros(0, dtype=np.float32)     # volume (LUFS) ao longo do original
        self._corrections: dict[tuple, float] = {}       # erro da estimativa do compressor
        self._correction = 0.0
        self._sample: CompressorSampleWorker | None = None
        self._thumbs: list[ThumbnailStripWorker] = []
        self._live = player.available()                  # False = usa o player do sistema
        self._playing_pieces: list[Piece] = []
        self._playing_edited = True
        self._shown_position = 0.0
        self.player = LivePlayer(self)
        self.player.position_changed.connect(self._player_moved)
        self.player.level_changed.connect(self._player_level)
        self.player.state_changed.connect(self._player_state)
        self.player.failed.connect(self._player_failed)
        self.player.muted.connect(lambda: self.status.setText(
            tr("Nenhuma saída de som disponível: tocando só a imagem.")))
        self._replay_timer = QTimer(self)
        self._replay_timer.setSingleShot(True)
        self._replay_timer.setInterval(180)
        self._replay_timer.timeout.connect(self._replay)
        self._sample_timer = QTimer(self)
        self._sample_timer.setSingleShot(True)
        self._sample_timer.setInterval(500)
        self._sample_timer.timeout.connect(self._measure_compressor)
        self._frame_timer = QTimer(self)
        self._frame_timer.setSingleShot(True)
        self._frame_timer.setInterval(120)
        self._frame_timer.timeout.connect(self._grab_frame)
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(350)
        self._load_timer.timeout.connect(self._load)
        self._build_ui()
        self._load_choices()
        self.player.frame_ready.connect(self.frame.set_image)
        for combo in (self.level_combo, self.compressor_combo, self.fade_in_combo,
                      self.fade_out_combo, self.joint_combo):
            combo.currentIndexChanged.connect(self._marks_changed)
        self._marks_changed()

    # ------------------------------------------------------------------ interface
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 0)
        root.setSpacing(0)
        page = self.page = ScrollColumn(self, spacing=14)
        root.addWidget(page, 1)
        page.add(PageHeader(
            "Editar vídeo",
            "Tire o que sobra de uma live, aula ou palestra, acerte o som e salve pronto para "
            "publicar.", self))
        page.add(self._source_group())
        page.add(SectionLabel("Começo, fim e cortes", self))
        page.add(self._times_group())
        page.add(SectionLabel("Som", self))
        page.add(self._sound_group())
        page.add(SectionLabel("Entrada, saída e emendas", self))
        page.add(self._finish_group())
        page.add(SectionLabel("Arquivo final", self))
        page.add(self._output_group())
        page.add_stretch()
        root.addWidget(self._action_bar())

    def _path_row(self, parent, title: str, subtitle: str, field: TextField,
                  button: Button) -> QWidget:
        row = QWidget(parent)
        column = QVBoxLayout(row)
        column.setContentsMargins(16, 12, 16, 14)
        column.setSpacing(8)
        column.addWidget(Headline(title, row))
        column.addWidget(Muted(subtitle, row))
        line = QHBoxLayout()
        line.setSpacing(10)
        line.addWidget(field, 1)
        line.addWidget(button)
        column.addLayout(line)
        return row

    def _source_group(self) -> InsetGroup:
        group = InsetGroup(self)
        self.source_edit = TextField("Arquivo de vídeo", group)
        self.source_edit.textChanged.connect(self._source_changed)
        button = Button("Escolher arquivo", "folder", "secondary", group)
        button.clicked.connect(self._choose_source)
        group.add_row(self._path_row(
            group, "Vídeo de origem",
            "O original nunca é alterado. Um vídeo baixado pelo app também abre aqui pelo "
            "botão de tesoura na Fila e no Histórico.", self.source_edit, button))
        return group

    def _times_group(self) -> InsetGroup:
        group = InsetGroup(self)
        host = QWidget(group)
        column = QVBoxLayout(host)
        column.setContentsMargins(16, 14, 16, 14)
        column.setSpacing(12)

        self.top_line = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.top_line.setSpacing(18)
        self.frame = FrameView(host)
        self.frame.clicked.connect(self._toggle_play)
        self.top_line.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignTop)
        self.top_line.addWidget(self._cursor_panel(host), 1)
        column.addLayout(self.top_line)

        self.timeline = Timeline(host)
        self.timeline.seeked.connect(self.seek)
        self.timeline.toggled.connect(self._toggle_play)
        self.timeline.thumbs_needed.connect(self._load_thumbs)
        self.timeline.start_dragged.connect(lambda t: self._drag_mark(self.start_edit, t))
        self.timeline.end_dragged.connect(lambda t: self._drag_mark(self.end_edit, t))
        column.addWidget(self.timeline)
        zoom_line = QHBoxLayout()
        zoom_line.setSpacing(6)
        self.summary = Muted("", host)
        zoom_line.addWidget(self.summary, 1)
        for icon, tip, action in (
                ("minus", "Afastar a linha do tempo", lambda: self.timeline.zoom(2.0)),
                ("plus", "Aproximar a linha do tempo no cursor", lambda: self.timeline.zoom(0.5)),
                ("limit", "Mostrar o vídeo inteiro", self.timeline.show_all)):
            zoom = IconButton(icon, tip, host)
            zoom.clicked.connect(lambda _checked=False, run=action: run())
            zoom_line.addWidget(zoom)
        column.addLayout(zoom_line)
        group.add_row(host)

        times = QWidget(group)
        line = QHBoxLayout(times)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.start_edit = TextField("começo 00:00:00", times)
        self.end_edit = TextField("fim do vídeo", times)
        for field, name in ((self.start_edit, "Começo do vídeo editado"),
                            (self.end_edit, "Fim do vídeo editado")):
            field.setFixedWidth(130)
            field.setAccessibleName(tr(name))
            field.textChanged.connect(self._marks_changed)
            line.addWidget(field)
        group.add_row(SettingRow(
            "Começo e fim", "Use mm:ss ou hh:mm:ss. Em branco, vale o começo ou o fim do "
            "arquivo.", times, group))

        removed = QWidget(group)
        removed_column = QVBoxLayout(removed)
        removed_column.setContentsMargins(16, 12, 16, 14)
        removed_column.setSpacing(8)
        removed_column.addWidget(Headline("Trechos para tirar do meio", removed))
        removed_column.addWidget(Muted(
            "Avisos, pausas ou erros que não devem ir para o vídeo final. Os tempos são os do "
            "vídeo original.", removed))
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setSpacing(8)
        removed_column.addLayout(self.rows_layout)
        self.add_button = Button("Digitar um trecho", "plus", "secondary", removed)
        self.add_button.clicked.connect(lambda: self._add_row(focus=True))
        removed_column.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignLeft)
        group.add_row(removed)
        return group

    def _cursor_panel(self, parent) -> QWidget:
        panel = QWidget(parent)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.play_button = PrimaryButton("Tocar", "play", panel)
        self.play_button.clicked.connect(self._toggle_play)
        self.play_button.setVisible(self._live)
        head.addWidget(self.play_button)
        head.addWidget(Headline("Cursor em", panel))
        self.position_edit = TextField("", panel)
        self.position_edit.setFixedWidth(120)
        self.position_edit.setAccessibleName(tr("Posição do cursor"))
        self.position_edit.setText("00:00")
        self.position_edit.editingFinished.connect(self._position_typed)
        head.addWidget(self.position_edit)
        head.addStretch(1)
        column.addLayout(head)
        steps = QHBoxLayout()
        steps.setSpacing(6)
        self._player_buttons: list[Button] = []
        for label, delta in STEPS:
            button = Button(label, "", "ghost", panel)
            button.setMinimumWidth(48)
            button.clicked.connect(
                lambda _checked=False, d=delta: self.seek(self.timeline.position + d))
            steps.addWidget(button)
            self._player_buttons.append(button)
        steps.addStretch(1)
        column.addLayout(steps)
        marks = QHBoxLayout()
        marks.setSpacing(8)
        self.begin_button = Button("Começar aqui", "check", "secondary", panel)
        self.begin_button.clicked.connect(
            lambda: self.start_edit.setText(field_time(self.timeline.position)))
        self.finish_button = Button("Terminar aqui", "stop", "secondary", panel)
        self.finish_button.clicked.connect(
            lambda: self.end_edit.setText(field_time(self.timeline.position)))
        marks.addWidget(self.begin_button)
        marks.addWidget(self.finish_button)
        marks.addStretch(1)
        column.addLayout(marks)
        extra = QHBoxLayout()
        extra.setSpacing(8)
        self.cut_button = Button("Tirar a partir daqui", "cut", "secondary", panel)
        self.cut_button.clicked.connect(self._cut_clicked)
        self.watch_button = Button("Assistir daqui", "play", "secondary", panel)
        self.watch_button.setToolTip(tr("Abre 20 segundos, com som, no seu player de vídeo"))
        self.watch_button.clicked.connect(self._watch)
        extra.addWidget(self.cut_button)
        extra.addWidget(self.watch_button)
        extra.addStretch(1)
        column.addLayout(extra)
        self.adjusted_line = QWidget(panel)
        adjusted = QHBoxLayout(self.adjusted_line)
        adjusted.setContentsMargins(0, 2, 0, 0)
        adjusted.setSpacing(10)
        self.adjusted_switch = Switch(self.adjusted_line)
        self.adjusted_switch.setChecked(True)
        self.adjusted_switch.setAccessibleName(tr("Tocar com os ajustes"))
        self.adjusted_switch.toggled.connect(self._restart_soon)
        adjusted.addWidget(self.adjusted_switch)
        adjusted.addWidget(Muted("Tocar com os ajustes", self.adjusted_line, wrap=False))
        adjusted.addStretch(1)
        self.adjusted_line.setToolTip(tr("Ligado: já com cortes, fades, volume e compressor. "
                                         "Desligado: o vídeo original."))
        self.meter = LevelMeter(panel)
        for widget in (self.adjusted_line, self.meter):
            widget.setVisible(self._live)
            column.addWidget(widget)
        self.watch_button.setVisible(not self._live)
        self._player_buttons += [self.play_button, self.begin_button, self.finish_button, self.cut_button]
        return panel

    def _select(self, parent, choices) -> Select:
        combo = Select(parent)
        for label, value in choices:
            combo.addItem(label, userData=value)
        return combo

    def _sound_group(self) -> InsetGroup:
        group = InsetGroup(self)
        self.level_combo = self._select(group, LEVELS)
        group.add_row(SettingRow(
            "Nivelar o volume", "Mede só o que fica no vídeo e leva ao volume escolhido, "
            "segurando os picos.", self.level_combo, group))
        self.compressor_combo = self._select(group, COMPRESSORS)
        group.add_row(SettingRow(
            "Compressor", "Aproxima a voz baixa da voz alta. Bom para quem ora fala perto, ora "
            "longe do microfone.", self.compressor_combo, group))
        return group

    def _finish_group(self) -> InsetGroup:
        group = InsetGroup(self)
        self.fade_in_combo = self._select(group, FADES)
        group.add_row(SettingRow(
            "Fade in", "A imagem sai do preto e o som sobe aos poucos no começo.",
            self.fade_in_combo, group))
        self.fade_out_combo = self._select(group, FADES)
        group.add_row(SettingRow(
            "Fade out", "A imagem vai para o preto e o som some aos poucos no final.",
            self.fade_out_combo, group))
        self.joint_combo = self._select(group, JOINTS)
        group.add_row(SettingRow(
            "Emendas", "O que aparece onde um trecho do meio foi tirado.", self.joint_combo,
            group))
        return group

    def _output_group(self) -> InsetGroup:
        group = InsetGroup(self)
        self.codec_combo = self._select(group, CODECS)
        group.add_row(SettingRow("Codec de vídeo", "A resolução do original é mantida.",
                                 self.codec_combo, group))
        self.codec_combo.currentIndexChanged.connect(self._gpu_text)
        self.gpu_switch = Switch(group)
        self.gpu_row = SettingRow(
            "Usar a placa de vídeo", "Procurando uma placa de vídeo compatível…",
            self.gpu_switch, group)
        group.add_row(self.gpu_row)
        self.quality_combo = self._select(group, QUALITIES)
        group.add_row(SettingRow("Qualidade do vídeo",
                                 "Quanto maior a qualidade, maior o arquivo final.",
                                 self.quality_combo, group))
        self.destination_edit = TextField("A saída será sugerida ao escolher o arquivo", group)
        self.destination_edit.textChanged.connect(self._update_enabled)
        button = Button("Escolher local", "save", "secondary", group)
        button.clicked.connect(self._choose_destination)
        group.add_row(self._path_row(
            group, "Salvar resultado", "Use .mp4, .mkv ou .mov. Um arquivo existente nunca é "
            "substituído.", self.destination_edit, button))
        return group

    def _action_bar(self) -> QWidget:
        bar = QWidget(self)
        column = QVBoxLayout(bar)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(Divider(bar))
        self.progress_host = QWidget(bar)
        progress_row = QHBoxLayout(self.progress_host)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(10)
        self.progress = ProgressBar(self.progress_host)
        self.progress_percent = Muted("0%", self.progress_host, wrap=False)
        self.progress_percent.setFixedWidth(42)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_percent)
        self.progress_host.hide()
        column.addWidget(self.progress_host)

        row = QHBoxLayout()
        row.setContentsMargins(0, 14, 0, 16)
        row.setSpacing(10)
        self.status = Muted("Escolha um vídeo e marque onde ele começa e termina.", bar)
        row.addWidget(self.status, 1)
        self.open_button = Button("Abrir pasta", "folder", "ghost", bar)
        self.open_button.clicked.connect(self._open_folder)
        self.caption_button = Button("Gerar legenda", "captions", "ghost", bar)
        self.caption_button.clicked.connect(lambda: self.transcribe_requested.emit(self._output))
        self.cancel_button = Button("Cancelar", "close", "ghost", bar)
        self.cancel_button.clicked.connect(self._cancel)
        self.check_button = Button("Conferir cortes", "play", "secondary", bar)
        self.check_button.setToolTip(tr(
            "Toca a próxima emenda, a partir de 3 segundos antes" if self._live
            else "Abre uma prévia só com o começo, as emendas e o fim"))
        self.check_button.clicked.connect(self._check_joints)
        self.run_button = PrimaryButton("Salvar vídeo", "sparkle", bar)
        self.run_button.setMinimumWidth(150)
        self.run_button.clicked.connect(self._run)
        for button in (self.open_button, self.caption_button, self.cancel_button,
                       self.check_button, self.run_button):
            button.setMinimumHeight(42)
            row.addWidget(button)
        for button in (self.open_button, self.caption_button, self.cancel_button):
            button.hide()
        column.addLayout(row)
        return bar

    def resizeEvent(self, event):  # noqa: N802 - assinatura do Qt
        super().resizeEvent(event)
        # Em janela estreita os controles descem para baixo do quadro em vez de cortar.
        narrow = self.width() < 920
        self.top_line.setDirection(QBoxLayout.Direction.TopToBottom if narrow
                                   else QBoxLayout.Direction.LeftToRight)

    def showEvent(self, event):  # noqa: N802 - assinatura do Qt
        super().showEvent(event)
        if self._gpu_encoders is None:
            self.gpu_detection_requested.emit()

    # ------------------------------------------------------------------- escolhas salvas
    def _choices(self) -> tuple[tuple[str, Select], ...]:
        return (("editor_fade_in", self.fade_in_combo), ("editor_fade_out", self.fade_out_combo),
                ("editor_joint", self.joint_combo), ("editor_leveling", self.level_combo),
                ("editor_compressor", self.compressor_combo), ("editor_codec", self.codec_combo),
                ("editor_quality", self.quality_combo))

    def _load_choices(self) -> None:
        for name, combo in self._choices():
            combo.setCurrentIndex(max(0, combo.findData(getattr(self.cfg, name))))
        self.gpu_switch.setChecked(self.cfg.editor_use_gpu)

    def _save_choices(self) -> None:
        for name, combo in self._choices():
            setattr(self.cfg, name, combo.currentData())
        self.cfg.editor_use_gpu = self.gpu_switch.isChecked()
        self.cfg.save()

    def set_gpu(self, gpu) -> None:
        self._gpu_encoders = list(gpu.encoders)
        self._gpu_text()

    def _gpu_text(self, *_args) -> None:
        if self._gpu_encoders is None:
            return
        codec = str(self.codec_combo.currentData())
        found = gpu_encoder_for(codec, self._gpu_encoders)
        self.gpu_row.subtitle.setText(
            f"{tr('Bem mais rápido. Encontrada')}: {BACKEND_NAMES[backend_of(found)]}. "
            + tr("Se ela recusar o vídeo, o app continua na CPU.") if found else
            tr("Nenhuma placa compatível com este codec foi encontrada; o app usa a CPU."))

    # ------------------------------------------------------------------ origem
    def set_toolchain(self, toolchain) -> None:
        self.toolchain = toolchain
        self._load_timer.start()

    def set_media(self, path: str) -> None:
        self.source_edit.setText(path)

    def _source(self) -> str:
        return self.source_edit.text().strip().strip('"')

    def _choose_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Selecionar vídeo"), "", VIDEO_FILTER)
        if path:
            self.source_edit.setText(path)

    def _choose_destination(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Salvar resultado"), self.destination_edit.text().strip(),
            "MP4 (*.mp4);;MKV (*.mkv);;MOV (*.mov)")
        if path:
            self.destination_edit.setText(path)

    def _source_changed(self, *_args) -> None:
        self._load_timer.start()
        self._update_enabled()

    def _load(self) -> None:
        """Troca de vídeo: zera as marcas e começa a ler a duração e o volume."""
        source = self._source()
        valid = bool(source) and Path(source).is_file()
        if not self.toolchain or (valid and source == self._loaded):
            return
        self.player.stop()
        for job in (*self._waves, *self._thumbs):
            job.cancel()
        self._levels = np.zeros(0, dtype=np.float32)
        self._correction = 0.0
        self.meter.clear()
        self._loaded = source if valid else ""
        self.duration = 0.0
        self._pending = None
        for row in list(self.rows):
            self._drop_row(row)
        self.start_edit.clear()
        self.end_edit.clear()
        self.timeline.reset()
        self.frame.set_image(QImage())
        self.position_edit.setText("00:00")
        self._marks_changed()
        if not valid:
            return
        self.destination_edit.setText(str(default_destination(Path(source))))
        worker = WaveformWorker(Path(source), self.toolchain, self)
        self._waves.append(worker)
        worker.duration_ready.connect(lambda value, s=source: self._duration_ready(s, value))
        worker.wave_ready.connect(lambda levels, s=source: self._wave_ready(s, levels))
        worker.loudness_ready.connect(lambda levels, s=source: self._loudness_ready(s, levels))
        worker.finished.connect(lambda w=worker: self._wave_finished(w))
        worker.start()

    def _wave_finished(self, worker: WaveformWorker) -> None:
        if worker in self._waves:
            self._waves.remove(worker)
        worker.deleteLater()
        self._sample_timer.start()      # agora com o volume do vídeo inteiro

    def _duration_ready(self, source: str, duration: float) -> None:
        if source != self._loaded:
            return
        self.duration = duration
        self.timeline.reset(duration)
        self._marks_changed()
        if duration:
            self._set_live(player.available())
            self._frame_timer.start()
        else:
            self._show_error("Não foi possível ler a duração do vídeo.")

    def _wave_ready(self, source: str, levels) -> None:
        if source == self._loaded:
            self.timeline.set_wave(levels, WAVE_STEP)

    def _loudness_ready(self, source: str, levels) -> None:
        if source == self._loaded:
            self._levels = levels
            self._sound_changed()

    def _load_thumbs(self, moments: list) -> None:
        """Uma leva por vez: a nova (outro zoom ou outro vídeo) interrompe a anterior."""
        if not self.toolchain or not self._loaded:
            return
        for job in self._thumbs:
            job.cancel()
        source = self._loaded
        worker = ThumbnailStripWorker(Path(source), moments, self.toolchain, self)
        self._thumbs.append(worker)
        worker.ready.connect(lambda moment, data, s=source: self._thumb_ready(s, moment, data))
        worker.finished.connect(lambda w=worker: self._thumbs_finished(w))
        worker.start()

    def _thumb_ready(self, source: str, moment: float, data: bytes) -> None:
        if source == self._loaded:
            self.timeline.add_thumb(moment, data)

    def _thumbs_finished(self, worker: ThumbnailStripWorker) -> None:
        if worker in self._thumbs:
            self._thumbs.remove(worker)
        worker.deleteLater()

    # -------------------------------------------------------------- som ajustado
    def _pieces(self) -> list[Piece] | None:
        with contextlib.suppress(EditError):
            return kept_pieces(self._options(), self.duration)
        return None

    def _plan(self, pieces: list[Piece]) -> AudioPlan:
        return estimated_plan(self._options(), self._levels, pieces, self._correction)

    def _sound_changed(self) -> None:
        """Atualiza a onda ajustada e o texto do volume com o que está escolhido agora."""
        pieces = self._pieces() if self.duration else None
        if pieces is None:
            return
        options = self._options()
        self.timeline.set_adjustment(pieces, self._plan(pieces), options.fade_in,
                                     options.fade_out)
        self.meter.set_target(None if options.leveling == "off" else float(options.leveling))
        text = (f"{tr('Vídeo final')}: {format_clock(total_length(pieces))} · "
                f"{tr('original')}: {format_clock(self.duration)}")
        original = loudness_of(kept_levels(self._levels, pieces))
        if original is not None:
            target = original if options.leveling == "off" else float(options.leveling)
            text += f" · {tr('volume')}: {original:.0f} → {target:.0f} LUFS".replace("-", "−")
        self.summary.setText(text)

    def _measure_compressor(self) -> None:
        """Mede o compressor numa amostra; até lá, o player usa a estimativa."""
        if self._sample is not None or self._waves or not self.toolchain or not len(self._levels):
            return
        pieces = self._pieces()
        if pieces is None:
            return
        options = self._options()
        if options.compressor == "off":
            return
        key = (self._loaded, options.compressor, tuple(pieces))
        if key in self._corrections:
            self._apply_correction(self._corrections[key])
            return
        plan = compressor_plan(options, loudness_of(kept_levels(self._levels, pieces)))
        sample = sample_pieces(pieces)
        estimate = loudness_of(apply_plan(kept_levels(self._levels, sample), plan))
        if estimate is None:
            return
        worker = CompressorSampleWorker(key, options, sample, plan, estimate, self.toolchain, self)
        self._sample = worker
        worker.measured.connect(self._compressor_measured)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _compressor_measured(self, key, correction: float) -> None:
        self._sample = None
        self._corrections[key] = correction
        self._sample_timer.start()       # aplica, ou mede de novo se algo mudou no meio

    def _apply_correction(self, correction: float) -> None:
        if abs(correction - self._correction) < 0.2:
            return
        self._correction = correction
        self._sound_changed()
        if self.player.playing:
            self._restart_soon()

    # ------------------------------------------------------------------- player
    def _toggle_play(self) -> None:
        if not self.duration or not self._live:
            return
        if self.player.playing:
            self.player.stop()
        else:
            self._play()

    def _play(self) -> None:
        if not self.toolchain:
            return
        self._replay_timer.stop()
        edited = self.adjusted_switch.isChecked()
        with self._reporting():
            if edited:
                options = self._options()
                pieces = kept_pieces(options, self.duration)
                plan = self._plan(pieces)
            else:
                options = EditOptions(Path(self._loaded), Path("previa.mp4"), fade_in=0,
                                      fade_out=0, leveling="off")
                pieces, plan = [Piece(0.0, self.duration)], AudioPlan()
            position = source_to_edited(pieces, self.timeline.position)
            if position >= total_length(pieces) - 0.1:
                position = 0.0           # no fim (ou depois dele), recomeça
            self._playing_pieces, self._playing_edited = pieces, edited
            self.player.play(Path(self.toolchain.ffmpeg), options, pieces, plan, position)

    def _restart_soon(self, *_args) -> None:
        if self.player.playing:
            self._replay_timer.start()

    def _replay(self) -> None:
        if self.player.playing:
            self._play()

    def _player_moved(self, position: float) -> None:
        if self._replay_timer.isActive():
            return                       # a pessoa acabou de mexer no cursor
        moment = edited_to_source(self._playing_pieces, position)
        if abs(moment - self._shown_position) < 0.04:
            return
        self._shown_position = moment
        self.timeline.set_position(moment)
        if not self.position_edit.hasFocus():
            self.position_edit.setText(field_time(int(moment)))

    def _player_level(self, level: float) -> None:
        index = int(self.timeline.position / LOUDNESS_STEP)
        before = float(self._levels[index]) if index < len(self._levels) else METER_FLOOR
        self.meter.set_levels(before, level)

    def _player_state(self, playing: bool) -> None:
        self.play_button.setText("Pausar" if playing else "Tocar")
        self.play_button.set_icon_name("pause" if playing else "play")
        self.frame.set_playable(self._live and bool(self.duration) and not playing)
        if not playing:
            self.meter.clear()
            self.position_edit.setText(field_time(self.timeline.position))

    def _player_failed(self, message: str) -> None:
        """Volta ao quadro parado e ao player do sistema, só para este vídeo."""
        self._set_live(False)
        self._show_error(message)

    def _set_live(self, live: bool) -> None:
        self._live = live
        for widget in (self.play_button, self.adjusted_line, self.meter):
            widget.setVisible(live)
        self.watch_button.setVisible(not live)
        self.frame.set_playable(live and bool(self.duration))

    def _play_joint(self) -> None:
        """A próxima emenda depois do cursor; depois da última, volta à primeira."""
        pieces = self._pieces()
        if pieces is None:
            self._play()                 # mostra o erro de tempo
            return
        starts = [piece.end for piece in pieces[:-1]] or [pieces[0].start + JOINT_LEAD]
        ahead = [moment for moment in starts if moment - JOINT_LEAD > self.timeline.position + 0.5]
        moment = max(0.0, (ahead or starts)[0] - JOINT_LEAD)
        self.adjusted_switch.setChecked(True)
        self.timeline.set_position(moment)
        self._play()

    def hideEvent(self, event):  # noqa: N802 - assinatura do Qt
        super().hideEvent(event)
        self.player.stop()               # trocar de aba não deixa o som tocando sozinho

    # ------------------------------------------------------------------ cursor
    def seek(self, moment: float) -> None:
        if not self.duration:
            return
        self.timeline.set_position(moment)
        self.position_edit.setText(field_time(self.timeline.position))
        if self.player.playing:
            self._replay_timer.start()
        else:
            self._frame_timer.start()

    def _position_typed(self) -> None:
        try:
            self.seek(parse_moment(self.position_edit.text()))
        except EditError as exc:
            self.position_edit.setText(field_time(self.timeline.position))
            self._show_error(str(exc))

    def _grab_frame(self) -> None:
        """Um quadro por vez; se o cursor andou durante a leitura, busca o novo em seguida."""
        if not self.toolchain or not self._loaded or not self.duration or self._grabber:
            return
        # No último instante não há mais quadro para ler.
        moment = max(0.0, min(self.timeline.position, self.duration - 0.2))
        grabber = FrameGrabber(Path(self.toolchain.ffmpeg), self._loaded, moment, self)
        self._grabber = grabber
        grabber.ready.connect(
            lambda source, image, at=self.timeline.position: self._frame_ready(source, image, at))
        grabber.finished.connect(grabber.deleteLater)
        grabber.start()

    def _frame_ready(self, source: str, image: QImage, moment: float) -> None:
        self._grabber = None
        if self.player.playing:
            return
        if source == self._loaded and not image.isNull():
            self.frame.set_image(image)
        if source != self._loaded or moment != self.timeline.position:
            self._frame_timer.start()

    # ------------------------------------------------------------------ marcas
    def _drag_mark(self, field: TextField, moment: float) -> None:
        field.setText(field_time(moment))
        self.seek(moment)

    def _cut_clicked(self) -> None:
        moment = self.timeline.position
        if self._pending is None:
            self._pending = moment
        else:
            first, last = sorted((self._pending, moment))
            if last - first < 0.1:
                self._show_error("Mova o cursor até o fim do trecho que deve sair.")
                return
            self._pending = None
            self._add_row(field_time(first), field_time(last))
        self._marks_changed()

    def _add_row(self, start: str = "", end: str = "", focus: bool = False) -> None:
        if len(self.rows) >= MAX_REMOVED:
            return
        row = RemovedRow(start, end, self)
        row.changed.connect(self._marks_changed)
        row.dropped.connect(self._drop_row)
        self.rows.append(row)
        self.rows_layout.addWidget(row)
        if focus:
            row.start.setFocus(Qt.FocusReason.OtherFocusReason)
        self._marks_changed()

    def _drop_row(self, row: RemovedRow) -> None:
        self.rows.remove(row)
        self.rows_layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._marks_changed()

    def _bounds(self) -> tuple[float, float]:
        start = parse_moment(self.start_edit.text()) if self.start_edit.text().strip() else 0.0
        end = parse_moment(self.end_edit.text()) if self.end_edit.text().strip() else 0.0
        if self.end_edit.text().strip() and end <= start:
            raise EditError("O fim escolhido precisa ser posterior ao começo.")
        return start, end

    def _marks_changed(self, *_args) -> None:
        """Repassa o que foi digitado à linha do tempo e mostra a duração final ou o problema."""
        spans = []
        for row in self.rows:
            row.length.setText("")
            with contextlib.suppress(EditError):
                first, last = row.span()
                spans.append((first, last))
                row.length.setText(f"{tr('sai')} {format_clock(last - first)}")
        with contextlib.suppress(EditError):
            start, end = self._bounds()
            self.timeline.set_marks(start, min(end or self.duration, self.duration), spans)
        self.timeline.set_pending(self._pending)
        self.cut_button.setText("Tirar a partir daqui" if self._pending is None
                                else "Tirar até aqui")
        self.cut_button.updateGeometry()
        self.add_button.setEnabled(len(self.rows) < MAX_REMOVED)
        if not self.duration:
            self.summary.setText("")
        else:
            try:
                kept_pieces(self._options(), self.duration)
                self._sound_changed()
                self._sample_timer.start()
                if self._playing_edited:
                    self._restart_soon()
            except EditError as exc:
                self.summary.setText(tr(str(exc)))
        self._update_enabled()

    # ------------------------------------------------------------------ execução
    def _options(self) -> EditOptions:
        start, end = self._bounds()
        return EditOptions(
            source=Path(self._source()),
            destination=Path(self.destination_edit.text().strip()),
            start=start, end=end,
            removed=tuple(row.span() for row in self.rows if row.is_filled()),
            fade_in=float(self.fade_in_combo.currentData()),
            fade_out=float(self.fade_out_combo.currentData()),
            joint=str(self.joint_combo.currentData()),
            leveling=str(self.level_combo.currentData()),
            compressor=str(self.compressor_combo.currentData()),
            video_codec=str(self.codec_combo.currentData()),
            use_gpu=self.gpu_switch.isChecked(),
            quality=str(self.quality_combo.currentData()),
        )

    def _update_enabled(self, *_args) -> None:
        if not hasattr(self, "run_button"):
            return
        ready = bool(self.duration) and self._source() == self._loaded
        for button in self._player_buttons:
            button.setEnabled(ready)
        idle = ready and not self.has_active_work()
        self.watch_button.setEnabled(idle)
        self.check_button.setEnabled(idle)
        self.run_button.setEnabled(idle and bool(self.destination_edit.text().strip()))

    def _run(self) -> None:
        if self._pending is not None:
            self._show_error("Falta marcar o fim do trecho que começou a ser tirado: mova o "
                             "cursor e clique em \"Tirar até aqui\".")
            return
        with self._reporting():
            destination = available_destination(Path(self.destination_edit.text().strip()))
            self.destination_edit.setText(str(destination))
            options = self._options()
            kept_pieces(options, self.duration)      # erro de tempo aparece antes de começar
            self._save_choices()
            self._start(options, "")

    def _check_joints(self) -> None:
        if self._live:
            self._play_joint()
            return
        with self._reporting():
            options = replace(self._options(), destination=self._preview_path())
            kept_pieces(options, self.duration)
            self._start(options, "joints")

    def _watch(self) -> None:
        start = min(self.timeline.position, max(0.0, self.duration - 1))
        with self._reporting():
            self._start(EditOptions(
                Path(self._source()), self._preview_path(), start=start,
                end=min(self.duration, start + WATCH_SECONDS), fade_in=0, fade_out=0), "watch")

    @contextlib.contextmanager
    def _reporting(self):
        try:
            yield
        except (EditError, OSError) as exc:
            self._show_error(str(exc))

    def _preview_path(self) -> Path:
        """Nome novo a cada prévia: no Windows o player pode ainda segurar a anterior."""
        if self._previews is None:
            self._previews = tempfile.TemporaryDirectory(prefix="baixador-ytdlp-editar-",
                                                         ignore_cleanup_errors=True)
        self._preview_count += 1
        return Path(self._previews.name) / f"previa-{self._preview_count}.mp4"

    def _start(self, options: EditOptions, preview: str) -> None:
        if self.has_active_work():
            return
        if not self.toolchain:
            self._show_error("As dependências ainda não estão prontas.")
            return
        self.player.stop()
        worker = EditWorker(options, self.toolchain, preview, self)
        self.worker = worker
        worker.progress.connect(lambda text: self.status.setText(tr(text)))
        worker.progress_value.connect(self._set_progress)
        worker.finished_ok.connect(
            self._preview_ready if preview
            else lambda path, source=str(options.source): self._done(path, source))
        worker.failed.connect(self._failed)
        worker.finished.connect(lambda w=worker: self._clear_worker(w))
        worker.start()
        self._set_progress(0)
        self.progress_host.show()
        self.cancel_button.show()
        self.open_button.hide()
        self.caption_button.hide()
        self._update_enabled()

    def _clear_worker(self, worker: EditWorker) -> None:
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()
        self._update_enabled()

    def has_active_work(self) -> bool:
        return bool(self.worker and self.worker.isRunning())

    def cancel_current(self) -> None:
        self._cancel()

    def _cancel(self) -> None:
        if self.worker is not None and self.has_active_work():
            self.worker.cancel()
            self.status.setText(tr("Cancelando…"))

    def _finish_ui(self) -> None:
        self.progress_host.hide()
        self.taskbar_progress.emit(-1.0)
        self.cancel_button.hide()
        self.open_button.setVisible(bool(self._output))
        self.caption_button.setVisible(bool(self._output))

    def _preview_ready(self, path: str) -> None:
        self._finish_ui()
        self.status.setText(tr("Prévia aberta no seu player de vídeo."))
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self._show_error("Nenhum player de vídeo abriu a prévia.")

    def _done(self, output: str, source: str) -> None:
        self._output = output
        self._finish_ui()
        self.status.setText(f"{tr('Vídeo pronto')}: {Path(output).name}")
        self.operation_finished.emit(output)
        self.edit_finished.emit(output, source, tr("Vídeo editado"))
        Toast.success("Vídeo pronto", f"{tr('Arquivo salvo em')} {output}",
                      parent=self.window(), duration=7000)

    def _failed(self, message: str) -> None:
        self._finish_ui()
        self.status.setText(tr(message))
        self._show_error(message)

    def _set_progress(self, value: int) -> None:
        percent = max(0, min(100, int(value)))
        self.progress.setValue(percent)
        self.progress_percent.setText(f"{percent}%")
        self.taskbar_progress.emit(float(percent))

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._output).parent)))

    def _show_error(self, message: str) -> None:
        Toast.error("Não foi possível editar o vídeo", message, parent=self.window(),
                    duration=8000)

    def shutdown(self) -> None:
        self._load_timer.stop()
        self._frame_timer.stop()
        self._sample_timer.stop()
        self.player.stop()
        for worker in (*self._waves, *self._thumbs, self.worker):
            if worker is not None and worker.isRunning():
                worker.cancel()
                worker.wait(5000)
        for reader in (self._grabber, self._sample):
            if reader is not None and reader.isRunning():
                reader.wait(5000)
        if self._previews is not None:
            self._previews.cleanup()
