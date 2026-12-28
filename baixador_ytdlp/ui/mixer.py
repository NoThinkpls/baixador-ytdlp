"""Mesa de som da página Editar: medidores em dB e os controles que se arrastam sobre eles."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..editor import GAIN_LIMIT
from . import theme
from .i18n import tr

FLOOR = -60.0
MARKS = (0, -6, -12, -18, -24, -30, -40, -50, -60)
GAIN_MARKS = (24, 12, 0, -12, -24)
YELLOW, RED = -9.0, -3.0
FALL = 1.5                # dB por atualização (20 ms): sobe na hora, desce devagar
HOLD = 60                 # atualizações com o risco de pico parado
GAIN_STEP = 0.5
SNAP = 0.75               # perto do zero o controle encaixa


def signed(value: float, decimals: int = 0) -> str:
    text = f"{abs(value):.{decimals}f}".replace(".", tr(","))
    return text if float(f"{value:.{decimals}f}") == 0 else f"{'+' if value > 0 else '−'}{text}"


class MixerStrip(QWidget):
    """Original | esquerdo e direito do som ajustado | volume.

    A barra cheia é o volume (400 ms) e a clara em cima dela é o pico, como numa mesa de som.
    """

    gain_dragged = Signal(float)          # a cada movimento
    gain_changed = Signal(float)          # ao soltar, no teclado ou no clique duplo
    threshold_changed = Signal(int)

    WIDTH = 172
    ORIGINAL, SCALE, LEFT, RIGHT, FADER = 24, 55, 77, 92, 128      # centros das colunas

    def __init__(self, parent=None):
        super().__init__(parent)
        self.before = FLOOR
        self.levels = [FLOOR, FLOOR]
        self.peaks = [FLOOR, FLOOR]
        self.holds = [FLOOR, FLOOR]
        self._held = [0, 0]
        self.target: float | None = None
        self.threshold: float | None = None
        self.gain = 0.0
        self._drag = ""
        self._grab = 0.0
        self.setFixedWidth(self.WIDTH)
        self.setMinimumHeight(200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Volume e medidores em dB"))
        self.setToolTip(tr(
            "Arraste o controle da direita para mudar o volume; clique duplo volta ao zero. "
            "A seta sobre a barra Original é o limiar do compressor e também se arrasta. "
            "O risco laranja é o volume final."))

    # ------------------------------------------------------------------- valores
    def set_levels(self, before: float, left: float, right: float, peak_left: float,
                   peak_right: float) -> None:
        self.before = max(FLOOR, before, self.before - FALL)
        for index, (level, peak) in enumerate(((left, peak_left), (right, peak_right))):
            self.levels[index] = max(FLOOR, level, self.levels[index] - FALL)
            self.peaks[index] = max(FLOOR, peak, self.peaks[index] - FALL)
            self._held[index] += 1
            if peak >= self.holds[index] or self._held[index] > HOLD:
                self.holds[index], self._held[index] = max(FLOOR, peak), 0
        self.update()

    def clear(self) -> None:
        self.before = FLOOR
        self.levels, self.peaks, self.holds = [FLOOR] * 2, [FLOOR] * 2, [FLOOR] * 2
        self.update()

    def set_target(self, target: float | None) -> None:
        self.target = target
        self.update()

    def set_threshold(self, threshold: float | None) -> None:
        self.threshold = threshold
        self.update()

    def set_gain(self, gain: float) -> None:
        self.gain = max(-GAIN_LIMIT, min(GAIN_LIMIT, gain))
        self.update()

    # ------------------------------------------------------------------ geometria
    def _span(self) -> tuple[float, float]:
        return 10.0, self.height() - 44.0

    def _level_y(self, value: float) -> float:
        top, bottom = self._span()
        return bottom - (bottom - top) * (max(FLOOR, min(0.0, value)) - FLOOR) / -FLOOR

    def _gain_y(self, value: float) -> float:
        top, bottom = self._span()
        return bottom - (bottom - top) * (value + GAIN_LIMIT) / (2 * GAIN_LIMIT)

    def _part_at(self, point: QPointF) -> str:
        top, bottom = self._span()
        if point.x() >= self.FADER - 18 and top - 10 <= point.y() <= bottom + 10:
            return "gain"
        if (self.threshold is not None and point.x() <= self.ORIGINAL + 14
                and abs(point.y() - self._level_y(self.threshold)) <= 10):
            return "threshold"
        return ""

    # --------------------------------------------------------------- mouse e teclado
    def mousePressEvent(self, event):  # noqa: N802 - assinatura do Qt
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        point = event.position()
        self._drag = self._part_at(point)
        if self._drag == "gain":
            # Pegando pelo botão ele não pula; clicando no trilho, vai até o ponto.
            offset = self._gain_y(self.gain) - point.y()
            self._grab = offset if abs(offset) <= 10 else 0.0
            self._move(point)
        elif self._drag == "threshold":
            self._grab = self._level_y(self.threshold or 0.0) - point.y()

    def mouseMoveEvent(self, event):  # noqa: N802 - assinatura do Qt
        if self._drag:
            self._move(event.position())
            return
        self.setCursor(Qt.CursorShape.SizeVerCursor if self._part_at(event.position())
                       else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _event):  # noqa: N802 - assinatura do Qt
        drag, self._drag = self._drag, ""
        if drag == "gain":
            self.gain_changed.emit(self.gain)

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - assinatura do Qt
        if self._part_at(event.position()) == "gain":
            self._drag = ""
            self.set_gain(0.0)
            self.gain_changed.emit(0.0)

    def _move(self, point: QPointF) -> None:
        top, bottom = self._span()
        share = max(0.0, min(1.0, (bottom - point.y() - self._grab) / max(1.0, bottom - top)))
        if self._drag == "gain":
            value = round((share * 2 - 1) * GAIN_LIMIT / GAIN_STEP) * GAIN_STEP
            value = 0.0 if abs(value) < SNAP else value
            if value != self.gain:
                self.set_gain(value)
                self.gain_dragged.emit(self.gain)
            return
        value = round(FLOOR + share * -FLOOR)
        if value != self.threshold:
            self.set_threshold(value)
            self.threshold_changed.emit(value)

    def keyPressEvent(self, event):  # noqa: N802 - assinatura do Qt
        step = {Qt.Key.Key_Up: GAIN_STEP, Qt.Key.Key_Down: -GAIN_STEP,
                Qt.Key.Key_PageUp: 3.0, Qt.Key.Key_PageDown: -3.0,
                Qt.Key.Key_Home: -self.gain}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        self.set_gain(self.gain + step)
        self.gain_changed.emit(self.gain)

    def focusInEvent(self, event):  # noqa: N802 - assinatura do Qt
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):  # noqa: N802 - assinatura do Qt
        super().focusOutEvent(event)
        self.update()

    # -------------------------------------------------------------------- desenho
    def _bar(self, painter: QPainter, center: float, width: float) -> QRectF:
        top, bottom = self._span()
        rect = QRectF(center - width / 2, top, width, bottom - top)
        painter.fillRect(rect, theme.qcolor("field"))
        return rect

    def _fill(self, painter: QPainter, rect: QRectF, low: float, high: float,
              opacity: float) -> None:
        painter.setOpacity(opacity)
        for start, end, color in ((FLOOR, YELLOW, "success"), (YELLOW, RED, "warning"),
                                  (RED, 0.0, "danger")):
            first, last = max(low, start), min(high, end)
            if last > first:
                y = self._level_y(last)
                painter.fillRect(QRectF(rect.left(), y, rect.width(), self._level_y(first) - y),
                                 theme.qcolor(color))
        painter.setOpacity(1.0)

    def paintEvent(self, _event):  # noqa: N802 - assinatura do Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.caption())
        center = Qt.AlignmentFlag.AlignCenter
        _top, bottom = self._span()

        def text(x: float, y: float, value: str, color: str = "text_secondary") -> None:
            painter.setPen(theme.qcolor(color))
            painter.drawText(QRectF(x - 32, y - 8, 64, 16), center, value)

        for mark in MARKS:
            text(self.SCALE, self._level_y(mark), str(abs(mark)), "text_tertiary")
        original = self._bar(painter, self.ORIGINAL, 12)
        painter.fillRect(QRectF(original.left(), self._level_y(self.before), original.width(),
                                bottom - self._level_y(self.before)),
                         theme.qcolor("text_tertiary"))
        for index, x in enumerate((self.LEFT, self.RIGHT)):
            rect = self._bar(painter, x, 12)
            self._fill(painter, rect, FLOOR, self.levels[index], 1.0)
            self._fill(painter, rect, self.levels[index], self.peaks[index], 0.4)
            if self.holds[index] > FLOOR:
                painter.fillRect(QRectF(rect.left(), self._level_y(self.holds[index]),
                                        rect.width(), 2),
                                 theme.qcolor("danger" if self.holds[index] > RED else "text"))
        if self.target is not None and self.target > FLOOR:
            painter.fillRect(QRectF(self.LEFT - 9, self._level_y(self.target) - 1,
                                    self.RIGHT - self.LEFT + 18, 2), theme.qcolor("warning"))
        if self.threshold is not None:
            y = self._level_y(self.threshold)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor("accent_text"))
            painter.drawRect(QRectF(original.left() - 2, y - 1, original.width() + 4, 2))
            painter.drawPolygon(QPolygonF([QPointF(original.left() - 13, y - 6),
                                           QPointF(original.left() - 2, y),
                                           QPointF(original.left() - 13, y + 6)]))
        self._paint_fader(painter, text)

        text(self.ORIGINAL, bottom + 16, tr("Original"))
        text(self.LEFT, bottom + 16, tr("E"))
        text(self.RIGHT, bottom + 16, tr("D"))
        text(self.FADER + 8, bottom + 16, tr("Volume"))
        text(self.ORIGINAL, bottom + 34, "—" if self.before <= FLOOR else signed(self.before))
        peak = max(self.holds)
        text((self.LEFT + self.RIGHT) / 2, bottom + 34, "—" if peak <= FLOOR else signed(peak))
        text(self.FADER + 8, bottom + 34, f"{signed(self.gain, 1)} dB", "text")

    def _paint_fader(self, painter: QPainter, text) -> None:
        top, bottom = self._span()
        painter.fillRect(QRectF(self.FADER - 2, top, 4, bottom - top), theme.qcolor("field"))
        for mark in GAIN_MARKS:
            y = self._gain_y(mark)
            painter.fillRect(QRectF(self.FADER + 5, y - 0.5, 5, 1), theme.qcolor("border_strong"))
            text(self.FADER + 25, y, signed(mark), "text_tertiary")
        y, zero = self._gain_y(self.gain), self._gain_y(0)
        painter.fillRect(QRectF(self.FADER - 2, min(y, zero), 4, abs(y - zero)),
                         theme.qcolor("accent"))
        painter.setPen(QPen(theme.qcolor("accent" if self.hasFocus() else "border_strong"),
                            2 if self.hasFocus() else 1))
        painter.setBrush(theme.qcolor("surface_active"))
        painter.drawRoundedRect(QRectF(self.FADER - 13, y - 9, 26, 18), 5, 5)
        painter.fillRect(QRectF(self.FADER - 8, y - 1, 16, 2), theme.qcolor("text"))
