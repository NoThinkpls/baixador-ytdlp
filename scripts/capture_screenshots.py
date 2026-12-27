"""Gera as capturas de tela do README em docs/images.

Usa uma pasta temporária e não grava configurações, então não toca no perfil real.
Uso: python scripts/capture_screenshots.py [página …]
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Perfil descartável: nada aqui pode tocar nas configurações reais.
os.environ["BAIXADOR_YTDLP_DATA_DIR"] = tempfile.mkdtemp(prefix="baixador-capturas-")

WANTED = {("dark", "baixar"), ("light", "ferramentas"), ("dark", "legendar"),
          ("dark", "configuracoes"), ("dark", "cortes"), ("dark", "editar")}
# O README mostra o app no Windows: pasta de exemplo e botões da moldura do Windows mesmo
# quando a captura roda no Linux ou no Mac (sem isso aparecia /root/Videos e o "X" do Linux).
SAMPLE_DOWNLOAD_DIR = r"C:\Users\Voce\Videos\baixador-ytdlp"


def sample_video(folder: Path) -> Path | None:
    """Uma "aula" desenhada aqui mesmo (sem gravação de ninguém) para a página Editar."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    slides = [("Já vamos começar", "#3B2F63", 0), ("Fotossíntese", "#1F5C4D", 1),
              ("Luz e energia", "#1D4E79", 2), ("Resumo da aula", "#7A4A1E", 3),
              ("Até a próxima", "#3B2F63", 0)]
    for index, (title, color, bars) in enumerate(slides):
        image = QImage(1280, 720, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QLinearGradient(0, 0, 1280, 720)
        shade.setColorAt(0, QColor(color).lighter(150))
        shade.setColorAt(1, QColor(color).darker(140))
        painter.fillRect(image.rect(), shade)
        font = QFont(theme_font())
        font.setPixelSize(92)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("white"))
        painter.drawText(QRectF(90, 90, 1100, 140), Qt.AlignmentFlag.AlignVCenter, title)
        painter.setPen(Qt.PenStyle.NoPen)
        for bar in range(bars * 2 + 1 if bars else 0):
            painter.setBrush(QColor(255, 255, 255, 90 + 20 * bar))
            height = 90 + (bar * 67 + index * 40) % 260
            painter.drawRoundedRect(QRectF(100 + bar * 150, 640 - height, 100, height), 14, 14)
        painter.end()
        image.save(str(folder / f"slide{index}.png"))
    times = (20, 45, 40, 50, 25)
    listing = "".join(f"file slide{i}.png\nduration {t}\n" for i, t in enumerate(times))
    (folder / "slides.txt").write_text(listing + f"file slide{len(times) - 1}.png\n",
                                       encoding="utf-8")
    # Música alta nas pontas e "fala" baixa, com pausas, no meio.
    sound = ("aevalsrc='if(between(t,20,155),0.05*(0.35+abs(sin(t*2.1)*sin(t*0.37)))"
             "*lt(mod(t,9),7.6),0.35*(0.7+0.3*sin(t*5)))*sin(2*PI*220*t)':d=180:s=48000")
    target = folder / "aula-gravada.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "concat", "-i", str(folder / "slides.txt"),
                    "-f", "lavfi", "-i", sound, "-r", "10", "-g", "20", "-t", "180", "-pix_fmt",
                    "yuv420p", "-preset", "ultrafast", str(target)], check=True)
    return target


def theme_font() -> str:
    from baixador_ytdlp.ui import theme
    return theme.headline().family()


def show_editor(page, video: Path, wait) -> None:
    from baixador_ytdlp.tools import Toolchain

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    page.set_toolchain(Toolchain(ytdlp=Path("yt-dlp"), ffmpeg=Path(ffmpeg), ffprobe=Path(ffprobe),
                                 bin_dir=video.parent))
    page.set_media(str(video))
    wait(4000)
    page.compressor_combo.setCurrentIndex(page.compressor_combo.findData("medium"))
    page.start_edit.setText("00:20")
    page.end_edit.setText("02:35")
    page._add_row("01:05", "01:20")
    page.seek(38)
    wait(2500)
    page._toggle_play()
    wait(4000)
    # Sem placa de som (CI, contêiner) a página avisa no rodapé; a imagem é do uso normal.
    page.status.setText("Escolha um vídeo e marque onde ele começa e termina.")


def main() -> int:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from baixador_ytdlp.config import Settings
    from baixador_ytdlp.tools import ToolManager
    from types import SimpleNamespace

    from baixador_ytdlp.ui import main_window as mw
    from baixador_ytdlp.ui import shell, theme

    shell.sys = SimpleNamespace(platform="win32")   # type: ignore[assignment]

    def wait(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    app = QApplication(sys.argv)
    mw.MainWindow.run_setup = lambda self, *args, **kwargs: None  # sem rede
    only = set(sys.argv[1:])            # nomes das páginas; vazio = todas
    out = ROOT / "docs" / "images"
    out.mkdir(parents=True, exist_ok=True)
    for mode in ("dark", "light"):
        theme.set_mode(mode)
        theme.apply(app)
        cfg = Settings(theme=mode, mica=False, history_enabled=False, resume_queue=False,
                       window_rect=[100, 60, 1180, 760], tray_notifications=False,
                       download_dir=SAMPLE_DOWNLOAD_DIR)
        cfg.save = lambda *args, **kwargs: None
        with tempfile.TemporaryDirectory() as tmp:
            window = mw.MainWindow(cfg, ToolManager(bin_dir=Path(tmp)))
            window.resize(1180, 760)
            window.show()
            wait(1500)
            pages = (("baixar", window.home), ("ferramentas", window.media_tools),
                     ("legendar", window.transcription), ("configuracoes", window.settings),
                     ("cortes", window.clips), ("editar", window.editor))
            for name, page in pages:
                if (mode, name) not in WANTED:
                    continue
                if only and name not in only:
                    continue
                window.switchTo(page)
                if name == "editar":
                    video = sample_video(Path(tmp))
                    if video is None:
                        print("editar: pulei, falta o ffmpeg no PATH")
                        continue
                    show_editor(page, video, wait)
                    bar = page.page.verticalScrollBar()
                    bar.setValue(page.frame.mapTo(page.page.widget(), page.frame.rect().topLeft())
                                 .y() - 50)
                wait(700)
                window.grab().save(str(out / f"{name}-{mode}.png"))
            window._quitting = True
            window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
