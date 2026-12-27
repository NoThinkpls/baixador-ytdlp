"""Linha do tempo da página Editar: volume do vídeo, o que fica, o que sai e o cursor."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..clips import format_clock
from . import theme
from .i18n import tr

HANDLE_REACH = 7          # px de tolerância para pegar a alça de começo ou de fim
MIN_VIEW = 10.0           # segundos visíveis no zoom máximo
MIN_KEPT = 0.5            # as alças nunca se cruzam
RULER = 20                # altura da régua de tempo
TICKS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200)


class Timeline(QWidget):
    """Clique ou arraste para mover o cursor; arraste as alças para mudar começo e fim."""

    seeked = Signal(float)
    start_dragged = Signal(float)
    end_dragged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duration = 0.0
        self.start = self.end = self.position = 0.0
        self.removed: list[tuple[float, float]] = []
        self.pending: float | None = None       # começo de um trecho a tirar, à espera do fim
        self.wave = np.zeros(0, dtype=np.float32)
        self.wave_step = 1.0
        self._view = (0.0, 0.0)
        self._drag = ""
        self.setFixedHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Linha do tempo"))
        self.setToolTip(tr("Clique para mover o cursor. Setas andam 1 s (com Shift, 10 s) e "
                           "Ctrl + roda do mouse aproxima."))

    # ------------------------------------------------------------------ dados
    def reset(self, duration: float = 0.0) -> None:
        self.duration = max(0.0, duration)
        self.start, self.end, self.position = 0.0, self.duration, 0.0
        self.removed, self.pending = [], None
        self.wave = np.zeros(0, dtype=np.float32)
        self._view = (0.0, self.duration)
        self.update()

    def set_wave(self, levels: np.ndarray, step: float) -> None:
        """Volume em cada ponto; em decibéis, para fala e música ficarem visíveis juntas."""
        decibels = 20 * np.log10(np.maximum(levels, 1.0) / 32768)
        self.wave = np.clip((decibels + 60) / 60, 0, 1)
        self.wave_step = step
        self.update()

    def set_marks(self, start: float, end: float, removed: list[tuple[float, float]]) -> None:
        self.start, self.end, self.removed = start, end, removed
        self.update()

    def set_pending(self, moment: float | None) -> None:
        self.pending = moment
        self.update()

    def set_position(self, moment: float) -> None:
        self.position = max(0.0, min(self.duration, moment))
        first, last = self._view
        if not first <= self.position <= last:
            self._show(self.position - (last - first) / 2, last - first)
        self.update()

    # ------------------------------------------------------------------- zoom
    @property
    def view(self) -> tuple[float, float]:
        return self._view

    def _show(self, first: float, span: float) -> None:
        span = max(min(MIN_VIEW, self.duration), min(self.duration, span))
        first = max(0.0, min(self.duration - span, first))
        self._view = (first, first + span)
        self.update()

    def zoom(self, factor: float, anchor: float | None = None) -> None:
        """Aproxima (``factor`` < 1) ou afasta, mantendo ``anchor`` no mesmo lugar da tela."""
        first, last = self._view
        span = last - first
        if span <= 0:
            return
        anchor = self.position if anchor is None else anchor
        share = (anchor - first) / span
        new = max(min(MIN_VIEW, self.duration), min(self.duration, span * factor))
        self._show(anchor - new * share, new)

    def show_all(self) -> None:
        self._show(0.0, self.duration)

    # ---------------------------------------------------------------- posições
    def _x(self, moment: float) -> float:
        first, last = self._view
        return (moment - first) / max(1e-6, last - first) * self.width()

    def _moment(self, x: float) -> float:
        first, last = self._view
        return max(0.0, min(self.duration, first + x / max(1, self.width()) * (last - first)))

    def _handle_at(self, x: float) -> str:
        gaps = [(abs(x - self._x(self.start)), "start"), (abs(x - self._x(self.end)), "end")]
        gap, name = min(gaps)
        return name if gap <= HANDLE_REACH else ""

    def _drag_to(self, x: float) -> None:
        moment = self._moment(x)
        if self._drag == "start":
            self.start_dragged.emit(max(0.0, min(moment, self.end - MIN_KEPT)))
        elif self._drag == "end":
            self.end_dragged.emit(min(self.duration, max(moment, self.start + MIN_KEPT)))
        else:
            self.seeked.emit(moment)

    def mousePressEvent(self, event):  # noqa: N802 - assinatura do Qt
        if event.button() == Qt.MouseButton.LeftButton and self.duration:
            x = event.position().x()
            self._drag = self._handle_at(x) or "seek"
            if self._drag == "seek":
                self._drag_to(x)

    def mouseMoveEvent(self, event):  # noqa: N802 - assinatura do Qt
        x = event.position().x()
        if self._drag:
            self._drag_to(x)
        elif self.duration:
            self.setCursor(Qt.CursorShape.SizeHorCursor if self._handle_at(x)
                           else Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, _event):  # noqa: N802 - assinatura do Qt
        self._drag = ""

    def wheelEvent(self, event):  # noqa: N802 - assinatura do Qt
        steps = event.angleDelta().y() / 120
        if not self.duration or not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()       # a roda sozinha continua rolando a página
            return
        self.zoom(0.8 ** steps, self._moment(event.position().x()))
        event.accept()

    def keyPressEvent(self, event):  # noqa: N802 - assinatura do Qt
        step = {Qt.Key.Key_Left: -1.0, Qt.Key.Key_Right: 1.0}.get(Qt.Key(event.key()), 0.0)
        if not step or not self.duration:
            super().keyPressEvent(event)
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            step *= 10
        self.seeked.emit(max(0.0, min(self.duration, self.position + step)))

    # ----------------------------------------------------------------- desenho
    def _is_kept(self, moment: float) -> bool:
        return self.start <= moment < self.end and not any(
            first <= moment < last for first, last in self.removed)

    def _paint_wave(self, painter: QPainter, top: float, height: float) -> None:
        first, last = self._view
        width = self.width()
        middle = top + height / 2
        kept, dropped = theme.qcolor("accent"), theme.qcolor("border_strong")
        for x in range(0, width, 3):
            begin = first + (last - first) * x / width
            finish = first + (last - first) * (x + 3) / width
            low = int(begin / self.wave_step)
            values = self.wave[low:max(low + 1, int(finish / self.wave_step))]
            half = max(1.0, float(values.max()) * (height / 2 - 4)) if len(values) else 1.0
            painter.fillRect(QRectF(x, middle - half, 2, half * 2),
                             kept if self._is_kept(begin) else dropped)

    def _paint_ruler(self, painter: QPainter) -> None:
        first, last = self._view
        painter.setFont(theme.caption())
        metrics = QFontMetrics(painter.font())
        room = metrics.horizontalAdvance("0:00:00") + 28
        wanted = (last - first) * room / max(1, self.width())
        step = next((tick for tick in TICKS if tick >= wanted), TICKS[-1])
        painter.setPen(theme.qcolor("text_tertiary"))
        moment = (int(first / step) + (1 if first % step else 0)) * step
        while moment <= last:
            x = self._x(moment)
            painter.drawLine(QPointF(x, 0), QPointF(x, 5))
            if x + room < self.width():
                painter.drawText(QPointF(x + 4, metrics.ascent() + 1), format_clock(moment))
            moment += step

    def paintEvent(self, _event):  # noqa: N802 - assinatura do Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, height = float(RULER), float(self.height() - RULER)
        body = QRectF(0.5, top + 0.5, self.width() - 1, height - 1)
        painter.setPen(QPen(theme.qcolor("accent" if self.hasFocus() else "border"), 1))
        painter.setBrush(theme.qcolor("field"))
        painter.drawRoundedRect(body, theme.RADIUS_SMALL, theme.RADIUS_SMALL)
        if not self.duration:
            painter.setPen(theme.qcolor("text_tertiary"))
            painter.setFont(theme.footnote())
            painter.drawText(body, Qt.AlignmentFlag.AlignCenter,
                             tr("Escolha um vídeo para ver a linha do tempo."))
            return
        self._paint_ruler(painter)
        painter.fillRect(QRectF(self._x(self.start), top + 1,
                                self._x(self.end) - self._x(self.start), height - 2),
                         theme.qcolor("accent_soft"))
        self._paint_wave(painter, top, height)
        removed = QColor(theme.qcolor("danger"))
        removed.setAlpha(60)
        spans = list(self.removed)
        if self.pending is not None:
            spans.append((min(self.pending, self.position), max(self.pending, self.position)))
        for begin, finish in spans:
            painter.fillRect(QRectF(self._x(begin), top + 1,
                                    max(2.0, self._x(finish) - self._x(begin)), height - 2),
                             removed)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.qcolor("accent"))
        for moment, side in ((self.start, 1), (self.end, -1)):
            x = self._x(moment)
            painter.drawRect(QRectF(min(x, x + 3 * side), top, 3, height))
            painter.drawRoundedRect(QRectF(min(x, x + 9 * side), top + height / 2 - 14, 9, 28),
                                    3, 3)
        x = self._x(self.position)
        painter.setBrush(theme.qcolor("text"))
        painter.drawRect(QRectF(x - 0.75, top - 4, 1.5, height + 4))
        painter.drawPolygon(QPolygonF([QPointF(x - 6, top - 8), QPointF(x + 6, top - 8),
                                       QPointF(x, top)]))
