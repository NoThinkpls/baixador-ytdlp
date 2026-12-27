"""Página 'Legendar': transcrição local de áudio e vídeo com faster-whisper."""
from __future__ import annotations

from collections import deque
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..config import IS_WINDOWS, Settings
from ..diagnostics import log_event
from ..media_tools import MediaToolOptions, available_destination, default_destination
from ..transcription import FORMATS, TranscriptionOptions
from ..workers import MediaToolWorker, PersistentTranscriptionWorker
from .components import (Button, Card, Divider, Headline, InsetGroup, LogView, Muted,
                         PageHeader, PrimaryButton, ProgressBar, ScrollColumn,
                         SectionLabel, Select, SettingRow, Stepper, Switch, TextField, Toast)
from .model_manager import ModelManagerDialog

LANGUAGES = [("Português", "pt"), ("Inglês", "en"), ("Espanhol", "es"),
             ("Francês", "fr"), ("Alemão", "de"), ("Italiano", "it"),
             ("Japonês", "ja"), ("Coreano", "ko"), ("Chinês", "zh"),
             ("Detectar automaticamente", "auto")]
MODELS = [("tiny — mais rápido", "tiny"), ("base — rápido", "base"),
          ("small — equilibrado", "small"), ("medium — recomendado", "medium"),
          ("large-v3-turbo — rápido e preciso", "large-v3-turbo"),
          ("large-v3 — mais preciso", "large-v3")]
TASKS = [("Transcrever no idioma original", "transcribe"),
         ("Traduzir para inglês", "translate")]
MEDIA_FILTER = ("Mídias (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.flv *.wmv *.mpeg *.mp3 "
                "*.wav *.flac *.aac *.ogg *.m4a *.opus *.m4b);;Todos os arquivos (*.*)")
MEDIA_SUFFIXES = frozenset(
    "." + item.removeprefix("*.") for item in MEDIA_FILTER.split("(", 1)[1].split(")", 1)[0].split())


def expand_media_paths(paths: list[str]) -> list[Path]:
    """Arquivos de mídia de uma seleção; pastas entram com as mídias de dentro.

    Pastas não são percorridas em profundidade: soltar a pasta errada não deve
    enfileirar centenas de arquivos de subpastas.
    """
    result: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        path = Path(raw)
        candidates = sorted(path.iterdir()) if path.is_dir() else [path]
        for item in candidates:
            if item.is_file() and item.suffix.lower() in MEDIA_SUFFIXES and item not in seen:
                seen.add(item)
                result.append(item)
    return result


class TranscriptionPage(QWidget):
    IDLE_RELEASE_MS = 10 * 60 * 1000
    # saída (a legenda) e origem (a mídia) — alimentam o histórico
    transcription_finished = Signal(str, str)
    # -1 informa que não há nenhuma transcrição ativa.
    taskbar_progress = Signal(float)
    embedded_finished = Signal(str)

    def __init__(self, cfg: Settings, parent=None):
        super().__init__(parent)
        self.setObjectName("transcriptionPage")
        self.cfg = cfg
        self.toolchain = None
        self.worker: PersistentTranscriptionWorker | None = None
        self._released_workers: set[PersistentTranscriptionWorker] = set()
        self.mux_worker: MediaToolWorker | None = None
        # Cada item guarda as próprias opções no momento em que entra na fila.
        # Antes a fila relia o formulário ao começar e, na conclusão, pegava a
        # origem do campo da tela — mexer na aba durante a fila podia embutir a
        # legenda no vídeo errado.
        self._pending: deque[tuple[TranscriptionOptions, bool]] = deque()
        self._current_opts: TranscriptionOptions | None = None
        self._current_embed = False
        self._paused = False
        self._build_ui()
        self.setAcceptDrops(True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 0)
        root.setSpacing(16)

        root.addWidget(PageHeader(
            "Legendar",
            "Transcrição local com faster-whisper. Usa CUDA quando dá, e CPU quando não dá.",
            self))

        page = ScrollColumn(self, spacing=14)
        root.addWidget(page, 1)

        page.add(SectionLabel("Arquivos", self))
        page.add(self._files_group())

        page.add(SectionLabel("Modelo", self))
        page.add(self._options_group())

        page.add(SectionLabel("Andamento", self))
        page.add(self._status_card())
        page.add(self._log_view(), 1)

        root.addWidget(self._action_bar())

    def _files_group(self) -> InsetGroup:
        group = InsetGroup(self)

        self.media_edit = TextField("Selecione ou arraste um vídeo ou áudio para cá", group)
        self.media_edit.setClearButtonEnabled(True)
        pick_media = Button("Selecionar", "media", "secondary", group)
        pick_media.clicked.connect(self._pick_media)
        group.add_row(self._path_row(
            group, "Arquivo de mídia",
            "Também aceita arrastar e soltar direto nesta página.",
            self.media_edit, pick_media))

        self.output_edit = TextField("A legenda será criada ao lado da mídia", group)
        self.output_edit.setClearButtonEnabled(True)
        pick_output = Button("Salvar como", "save", "secondary", group)
        pick_output.clicked.connect(self._pick_output)
        group.add_row(self._path_row(
            group, "Arquivo de saída",
            "Deixe em branco para gravar ao lado do arquivo de origem.",
            self.output_edit, pick_output))
        return group

    @staticmethod
    def _path_row(parent, title: str, subtitle: str, field: TextField,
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

    def _options_group(self) -> InsetGroup:
        group = InsetGroup(self)

        self.language = self._combo(LANGUAGES, self.cfg.transcription_language, group)
        self.language.currentIndexChanged.connect(
            lambda: self._save("transcription_language", self.language.currentData()))
        group.add_row(SettingRow("Idioma", "“Detectar automaticamente” custa um pouco mais.",
                                 self.language, group))

        self.model = self._combo(MODELS, self.cfg.transcription_model, group)
        self.model.currentIndexChanged.connect(
            lambda: self._save("transcription_model", self.model.currentData()))
        group.add_row(SettingRow("Modelo Whisper",
                                 "Modelos maiores acertam mais e demoram mais.",
                                 self.model, group))

        manage_models = Button("Gerenciar modelos", "settings", "secondary", group)
        manage_models.clicked.connect(self._manage_models)
        group.add_row(SettingRow(
            "Modelos no disco",
            "Baixe antes de usar, confira o espaço ocupado ou remova pesos antigos.",
            manage_models,
            group,
        ))

        self.task = self._combo(TASKS, self.cfg.transcription_task, group)
        self.task.currentIndexChanged.connect(
            lambda: self._save("transcription_task", self.task.currentData()))
        group.add_row(SettingRow(
            "Tarefa",
            "A tradução gera texto em inglês; o modelo Turbo é apenas para transcrição.",
            self.task,
            group,
        ))

        self.initial_prompt = TextField("Nomes próprios, siglas e termos técnicos", group)
        self.initial_prompt.setText(self.cfg.transcription_initial_prompt)
        self.initial_prompt.editingFinished.connect(
            lambda: self._save("transcription_initial_prompt", self.initial_prompt.text().strip()))
        group.add_row(SettingRow(
            "Vocabulário de contexto",
            "Ajuda o Whisper com nomes próprios e termos esperados; não é enviado à internet.",
            self.initial_prompt,
            group,
        ))

        self.max_chars = Stepper(group)
        self.max_chars.setRange(20, 100)
        self.max_chars.setValue(int(self.cfg.transcription_max_chars))
        self.max_chars.valueChanged.connect(
            lambda value: self._save("transcription_max_chars", int(value)))
        group.add_row(SettingRow(
            "Caracteres por linha",
            "Controla a largura máxima antes de quebrar a legenda.",
            self.max_chars,
            group,
        ))

        duration_controls = QWidget(group)
        duration_row = QHBoxLayout(duration_controls)
        duration_row.setContentsMargins(0, 0, 0, 0)
        duration_row.setSpacing(8)
        self.min_duration = TextField("mín. 0,8 s", duration_controls)
        self.max_duration = TextField("máx. 4,5 s", duration_controls)
        self.min_duration.setFixedWidth(105)
        self.max_duration.setFixedWidth(105)
        self.min_duration.setText(str(self.cfg.transcription_min_duration).replace(".", ","))
        self.max_duration.setText(str(self.cfg.transcription_max_duration).replace(".", ","))
        self.min_duration.editingFinished.connect(self._save_durations)
        self.max_duration.editingFinished.connect(self._save_durations)
        duration_row.addWidget(self.min_duration)
        duration_row.addWidget(self.max_duration)
        group.add_row(SettingRow(
            "Duração dos blocos",
            "Limites em segundos para evitar flashes curtos ou legendas longas demais.",
            duration_controls,
            group,
        ))

        format_items = [(label, key) for key, (label, _ext) in FORMATS.items()]
        self.output_format = self._combo(format_items, self.cfg.transcription_format, group)
        self.output_format.currentIndexChanged.connect(self._format_changed)
        group.add_row(SettingRow("Formato da legenda", "", self.output_format, group))

        self.aggressive = Switch(group)
        self.aggressive.setChecked(self.cfg.transcription_aggressive_filter)
        self.aggressive.checkedChanged.connect(
            lambda enabled: self._save("transcription_aggressive_filter", bool(enabled)))
        group.add_row(SettingRow(
            "Filtro anti-alucinação agressivo",
            "Descarta trechos repetidos que o modelo inventa no silêncio.",
            self.aggressive, group))

        self.batched = Switch(group)
        self.batched.setChecked(self.cfg.transcription_batched)
        self.batched.checkedChanged.connect(
            lambda enabled: self._save("transcription_batched", bool(enabled)))
        group.add_row(SettingRow(
            "Modo rápido na GPU NVIDIA",
            "Processa vários trechos ao mesmo tempo. Acelera arquivos longos; "
            "ignorado na CPU e no Mac.",
            self.batched, group))

        self.low_vram = Switch(group)
        self.low_vram.setChecked(self.cfg.transcription_low_vram)
        self.low_vram.checkedChanged.connect(
            lambda enabled: self._save("transcription_low_vram", bool(enabled)))
        group.add_row(SettingRow(
            "Economizar memória de vídeo",
            "Usa int8_float16 na GPU: cabe o Large v3 em placas de 4–6 GB com perda pequena.",
            self.low_vram, group))

        if IS_WINDOWS:
            self.download_cuda = Switch(group)
            self.download_cuda.setChecked(self.cfg.transcription_download_cuda)
            self.download_cuda.checkedChanged.connect(
                lambda enabled: self._save("transcription_download_cuda", bool(enabled)))
            group.add_row(SettingRow(
                "Baixar a aceleração para placa NVIDIA",
                "Cerca de 1 GB, uma vez só, na primeira legenda. Sem placa NVIDIA nada é baixado; "
                "desligado, a legenda usa a CPU.",
                self.download_cuda, group))

        self.model.currentIndexChanged.connect(self._sync_task_availability)
        self._sync_task_availability()
        return group

    def _sync_task_availability(self, *_args) -> None:
        """O Turbo não foi treinado para tradução: a opção fica indisponível com ele."""
        turbo = self.model.currentData() == "large-v3-turbo"
        model = self.task.model()
        for index in range(self.task.count()):
            if self.task.itemData(index) == "translate" and hasattr(model, "item"):
                item = model.item(index)
                if item is not None:
                    item.setEnabled(not turbo)
        if turbo and self.task.currentData() == "translate":
            self.task.setCurrentIndex(max(0, self.task.findData("transcribe")))

    def _status_card(self) -> Card:
        card = Card(self, padding=(16, 14, 16, 16), spacing=10)
        self.hardware = Headline("Hardware será detectado ao iniciar", card, wrap=True)
        card.body.addWidget(self.hardware)

        line = QHBoxLayout()
        line.setSpacing(12)
        self.progress = ProgressBar(card)
        self.progress.setValue(0)
        self.percent_label = Muted("0%", card)
        self.percent_label.setWordWrap(False)
        self.percent_label.setFixedWidth(46)
        self.progress.valueChanged.connect(
            lambda value: self.percent_label.setText(f"{value}%"))
        line.addWidget(self.progress, 1)
        line.addWidget(self.percent_label)
        card.body.addLayout(line)

        self.progress_label = Muted("Pronto para transcrever", card)
        card.body.addWidget(self.progress_label)
        queue_row = QHBoxLayout()
        queue_row.setSpacing(8)
        self.queue_label = Muted("", card)
        self.queue_label.setAccessibleName("Itens aguardando na fila de legendas")
        self.queue_label.hide()
        self.clear_queue_btn = Button("Esvaziar fila", "close", "ghost", card)
        self.clear_queue_btn.setToolTip("Remove os itens que ainda não começaram")
        self.clear_queue_btn.clicked.connect(self.clear_pending)
        self.clear_queue_btn.hide()
        queue_row.addWidget(self.queue_label, 1)
        queue_row.addWidget(self.clear_queue_btn)
        card.body.addLayout(queue_row)
        return card

    def clear_pending(self) -> None:
        count = len(self._pending)
        self._pending.clear()
        self._refresh_queue_label()
        if count:
            self._status(f"{count} item(ns) removido(s) da fila de legendas.")

    def _refresh_queue_label(self) -> None:
        if not hasattr(self, "queue_label"):
            return
        count = len(self._pending)
        if hasattr(self, "clear_queue_btn"):
            self.clear_queue_btn.setVisible(count > 0)
        if not count:
            self.queue_label.hide()
            return
        names = ", ".join(opts.media_path.name for opts, _embed in list(self._pending)[:3])
        more = f" e mais {count - 3}" if count > 3 else ""
        self.queue_label.setText(f"Na fila ({count}): {names}{more}")
        self.queue_label.show()

    def _log_view(self) -> LogView:
        self.log = LogView("O andamento da transcrição aparecerá aqui.", self)
        self.log.setMinimumHeight(160)
        return self.log

    def _action_bar(self) -> QWidget:
        bar = QWidget(self)
        column = QVBoxLayout(bar)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(Divider(bar))

        row = QHBoxLayout()
        row.setContentsMargins(0, 14, 0, 16)
        row.setSpacing(10)

        self.start_btn = PrimaryButton("Iniciar transcrição", "captions", bar)
        self.start_btn.setMinimumHeight(42)
        self.pause_btn = Button("Pausar", "pause", "secondary", bar)
        self.pause_btn.setMinimumHeight(42)
        self.cancel_btn = Button("Cancelar", "stop", "secondary", bar)
        self.cancel_btn.setMinimumHeight(42)
        self.open_btn = Button("Abrir pasta", "folder", "ghost", bar)
        self.open_btn.setMinimumHeight(42)
        self.release_btn = Button("Liberar memória", "sweep", "ghost", bar)
        self.release_btn.setMinimumHeight(42)
        self.release_btn.setToolTip(
            "Descarrega o modelo Whisper da GPU/RAM agora. O próximo item carrega de novo.")
        self.release_btn.clicked.connect(self.release_engine)
        self.release_btn.hide()
        # O modelo fica carregado entre itens para não recarregar a cada arquivo,
        # mas ocupava a VRAM para sempre (jogos e outros apps sentiam). Depois de
        # um tempo ocioso ele é descarregado sozinho.
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(self.IDLE_RELEASE_MS)
        self._idle_timer.timeout.connect(self.release_engine)

        self.start_btn.clicked.connect(self.start)
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.cancel_btn.clicked.connect(self.cancel)
        self.open_btn.clicked.connect(self.open_output_folder)
        self.pause_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.pause_btn.hide()
        self.cancel_btn.hide()

        row.addWidget(self.start_btn)
        row.addWidget(self.pause_btn)
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        row.addWidget(self.release_btn)
        row.addWidget(self.open_btn)
        column.addLayout(row)
        return bar

    @staticmethod
    def _combo(items, selected: str, parent) -> Select:
        combo = Select(parent)
        for label, value in items:
            combo.addItem(label, userData=value)
        for index in range(combo.count()):
            if combo.itemData(index) == selected:
                combo.setCurrentIndex(index)
                break
        combo.setMinimumWidth(230)
        return combo

    def _save(self, key: str, value) -> None:
        setattr(self.cfg, key, value)
        self.cfg.save()

    def _save_durations(self) -> None:
        try:
            minimum = float(self.min_duration.text().strip().replace(",", "."))
            maximum = float(self.max_duration.text().strip().replace(",", "."))
        except ValueError:
            minimum = self.cfg.transcription_min_duration
            maximum = self.cfg.transcription_max_duration
        minimum = max(0.2, min(5.0, minimum))
        maximum = max(minimum, min(15.0, maximum))
        self.cfg.transcription_min_duration = minimum
        self.cfg.transcription_max_duration = maximum
        self.cfg.save()
        self.min_duration.setText(str(minimum).replace(".", ","))
        self.max_duration.setText(str(maximum).replace(".", ","))

    def set_toolchain(self, toolchain) -> None:
        self.toolchain = toolchain

    def _manage_models(self) -> None:
        dialog = ModelManagerDialog(str(self.model.currentData()), self.window())
        dialog.exec()

    def _pick_media(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(self, "Selecionar mídias", "", MEDIA_FILTER)
        if paths:
            self.add_media_files(paths)

    def add_media_files(self, paths: list[str]) -> None:
        """Um arquivo preenche o formulário; vários (ou uma pasta) entram na fila."""
        files = expand_media_paths(paths)
        if not files:
            self._warn("Nenhum arquivo de áudio ou vídeo reconhecido na seleção.")
            return
        if len(files) == 1:
            self.set_media(str(files[0]))
            return
        if not self.toolchain:
            self._warn("As dependências ainda estão sendo verificadas.")
            return
        added = 0
        for media in files:
            opts = self._build_options(media, automatic=True)
            if opts is not None:
                self._enqueue(opts, False)
                added += 1
        if added:
            Toast.info("Fila de legendas", f"{added} arquivos adicionados com as opções atuais.",
                       parent=self.window(), duration=4500)

    def set_media(self, path: str) -> None:
        """Ponto de entrada usado pela fila, pelo histórico e pelo arrastar-e-soltar."""
        self.media_edit.setText(path)
        self.output_edit.setText(self._suggested_output(path))

    def _suggested_output(self, media: str = "") -> str:
        """Caminho sugerido da legenda. Nunca chama with_suffix num caminho vazio."""
        extension = FORMATS[self.output_format.currentData()][1]
        source = (media or self.media_edit.text()).strip()
        if not source:
            return ""
        return str(Path(source).with_suffix(extension))

    def _pick_output(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        fmt = self.output_format.currentData()
        label, extension = FORMATS[fmt]
        current = self.output_edit.text().strip() or self._suggested_output()
        path, _ = QFileDialog.getSaveFileName(self, "Salvar legenda", current,
                                              f"{label} (*{extension});;Todos os arquivos (*.*)")
        if path:
            self.output_edit.setText(str(Path(path).with_suffix(extension)))

    def _format_changed(self) -> None:
        fmt = self.output_format.currentData()
        self._save("transcription_format", fmt)
        if self.output_edit.text().strip():
            self.output_edit.setText(str(Path(self.output_edit.text()).with_suffix(FORMATS[fmt][1])))

    # ------------------------------------------------------ arrastar e soltar
    def dragEnterEvent(self, event):  # noqa: N802 - assinatura do Qt
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if any(Path(url.toLocalFile()).exists() for url in urls if url.toLocalFile()):
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802 - assinatura do Qt
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.toLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_media_files(paths)

    def enqueue_media(self, path: str, embed: bool = False) -> None:
        """Enfileira uma mídia vinda de um download sem interromper a atual."""
        opts = self._build_options(Path(path), automatic=True)
        if opts is None:
            return
        self._enqueue(opts, bool(embed))

    def _enqueue(self, opts: TranscriptionOptions, embed: bool) -> None:
        if self._busy():
            self._pending.append((opts, embed))
            self._status(f"Adicionado à fila de transcrição: {opts.media_path.name}")
            self._refresh_queue_label()
            return
        self._run(opts, embed)

    def has_active_work(self) -> bool:
        """Há transcrição ou incorporação rodando, ou itens esperando na fila."""
        return self._busy() or bool(self._pending)

    def is_running(self) -> bool:
        """Há transcrição ou incorporação avançando agora (pausada não conta)."""
        return self._busy() and not self._paused

    def _busy(self) -> bool:
        return bool((self.worker and self.worker.is_busy())
                    or (self.mux_worker and self.mux_worker.isRunning()))

    def _build_options(self, media: Path, *, automatic: bool = False) -> TranscriptionOptions | None:
        """Captura as escolhas do formulário AGORA; mudanças posteriores não afetam o item."""
        if not media.is_file():
            self._warn("Selecione um arquivo de áudio ou vídeo existente.")
            return None
        task = self.task.currentData()
        if task == "translate" and self.model.currentData() == "large-v3-turbo":
            self._warn("O Large v3 Turbo não foi treinado para tradução. Escolha o Large v3.")
            return None
        fmt = self.output_format.currentData()
        extension = FORMATS[fmt][1]
        typed = "" if automatic else self.output_edit.text().strip()
        output = available_destination(Path(typed or str(media.with_suffix(extension)))
                                       .with_suffix(extension))
        return TranscriptionOptions(
            media_path=media,
            output_path=output,
            language=self.language.currentData(),
            model_size=self.model.currentData(),
            output_format=fmt,
            aggressive_filter=self.aggressive.isChecked(),
            task=task,
            initial_prompt=self.initial_prompt.text().strip(),
            max_chars_per_line=self.max_chars.value(),
            min_duration=self.cfg.transcription_min_duration,
            max_duration=self.cfg.transcription_max_duration,
            batched=bool(self.cfg.transcription_batched),
            low_vram=bool(self.cfg.transcription_low_vram),
            download_cuda=bool(self.cfg.transcription_download_cuda),
        )

    def start(self, automatic: bool = False) -> None:
        if not self.toolchain:
            self._warn("As dependências ainda estão sendo verificadas.")
            return
        opts = self._build_options(Path(self.media_edit.text().strip()), automatic=automatic)
        if opts is None:
            return
        if self._busy():
            self._pending.append((opts, False))
            self._refresh_queue_label()
            Toast.info("Fila de legendas", f"{opts.media_path.name} vai começar em seguida.",
                       parent=self.window(), duration=4000)
            return
        self._run(opts, False)

    def _run(self, opts: TranscriptionOptions, embed: bool) -> None:
        if not self.toolchain:
            self._pending.appendleft((opts, embed))
            return
        self._current_opts = opts
        self._current_embed = bool(embed)
        # Só exibe o item atual; a execução nunca mais relê estes campos.
        self.media_edit.setText(str(opts.media_path))
        self.output_edit.setText(str(opts.output_path))
        self._refresh_queue_label()
        self.log.clear()
        self.progress.setValue(0)
        self.taskbar_progress.emit(0.0)
        self.progress_label.setText("Iniciando…")
        self.start_btn.setEnabled(True)
        self.start_btn.setText("Adicionar à fila")
        self.pause_btn.setEnabled(True)
        self.cancel_btn.setEnabled(True)
        self.pause_btn.show()
        self.cancel_btn.show()
        self._idle_timer.stop()
        self.release_btn.hide()
        if self.worker is None:
            worker = PersistentTranscriptionWorker(self.toolchain, self)
            self.worker = worker
            worker.status.connect(self._status)
            worker.progress.connect(self._set_progress)
            worker.finished_ok.connect(self._done)
            worker.cancelled.connect(self._cancelled)
            worker.failed.connect(self._failed)
        else:
            worker = self.worker
        log_event("Transcrição iniciada: %s", opts.media_path)
        try:
            worker.submit(opts)
        except RuntimeError as exc:
            self._failed(str(exc))

    def _status(self, message: str) -> None:
        self.log.appendPlainText(message)
        self.progress_label.setText(message)
        if message.startswith("Modelo pronto:"):
            self.hardware.setText(message.removeprefix("Modelo pronto: "))

    def _set_progress(self, value: int) -> None:
        """Atualiza a tela e o progresso nativo sem executar trabalho extra."""
        percent = max(0, min(100, int(value)))
        self.progress.setValue(percent)
        self.taskbar_progress.emit(float(percent))

    def toggle_pause(self) -> None:
        if not self.worker:
            return
        self._paused = not self._paused
        self.worker.pause(self._paused)
        self.pause_btn.setText("Continuar" if self._paused else "Pausar")
        self._status("Processamento pausado." if self._paused else "Processamento retomado.")

    def cancel(self) -> None:
        if self.worker:
            self.worker.cancel()
            self.cancel_btn.setEnabled(False)
            self._status("Cancelamento solicitado; parando ao terminar o segmento atual…")

    def _done(self, path: str) -> None:
        self._finish_controls()
        source = str(self._current_opts.media_path) if self._current_opts else ""
        self.transcription_finished.emit(path, source)
        Toast.success("Transcrição concluída", f"Legenda salva em {Path(path).name}",
                      parent=self.window(), duration=6000)
        if self._current_embed:
            self._start_soft_subtitle(source, path)
        else:
            QTimer.singleShot(0, self._start_next_pending)

    def _cancelled(self) -> None:
        self._finish_controls()
        self._status("Transcrição cancelada.")
        self._current_embed = False
        QTimer.singleShot(0, self._start_next_pending)

    def _failed(self, error: str) -> None:
        self._finish_controls()
        self._status(f"Erro: {error}")
        Toast.error("Falha na transcrição", error, parent=self.window(), duration=9000)
        self._current_embed = False
        QTimer.singleShot(0, self._start_next_pending)

    def _start_soft_subtitle(self, source: str, subtitle: str) -> None:
        media = Path(source)
        caption = Path(subtitle)
        if not self.toolchain or not media.is_file() or not caption.is_file():
            self._status("Legenda criada, mas não foi possível iniciar a incorporação automática.")
            self._current_embed = False
            return
        destination = default_destination(media, "soft_sub", caption)
        opts = self._current_opts
        language = ("en" if opts and opts.task == "translate"
                    else (opts.language if opts and opts.language != "auto" else ""))
        worker = MediaToolWorker(
            MediaToolOptions(
                source=media,
                destination=destination,
                operation="soft_sub",
                subtitles=caption,
                subtitle_language=language,
            ),
            self.toolchain,
            self,
        )
        self.mux_worker = worker
        worker.progress.connect(self._status)
        worker.progress_value.connect(self._set_progress)
        worker.finished_ok.connect(self._mux_done)
        worker.failed.connect(self._mux_failed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(lambda w=worker: self._clear_mux_worker(w))
        self._status("Incorporando a legenda como faixa, sem reencodar o vídeo…")
        worker.start()

    def _mux_done(self, output: str) -> None:
        self.embedded_finished.emit(output)
        self._status(f"Cópia legendada criada: {Path(output).name}")
        Toast.success(
            "Legenda incorporada",
            f"Arquivo salvo em {Path(output).name}",
            parent=self.window(),
            duration=6500,
        )

    def _mux_failed(self, error: str) -> None:
        self._status(f"A legenda foi criada, mas não foi possível incorporá-la: {error}")
        Toast.warning(
            "Legenda criada sem incorporação",
            error,
            parent=self.window(),
            duration=7500,
        )

    def _clear_mux_worker(self, worker: MediaToolWorker) -> None:
        if self.mux_worker is worker:
            self.mux_worker = None
        self._current_embed = False
        self.taskbar_progress.emit(-1.0)
        QTimer.singleShot(0, self._start_next_pending)

    def _start_next_pending(self) -> None:
        if ((self.worker and self.worker.is_busy())
                or (self.mux_worker and self.mux_worker.isRunning())
                or not self._pending):
            return
        opts, embed = self._pending.popleft()
        self._run(opts, embed)

    def release_engine(self) -> None:
        """Encerra o processo do Whisper ocioso, devolvendo VRAM e RAM."""
        worker = self.worker
        if (worker is None or worker.is_busy() or self._pending
                or (self.mux_worker and self.mux_worker.isRunning())):
            return
        self._idle_timer.stop()
        self.worker = None
        self.release_btn.hide()
        self._released_workers.add(worker)
        worker.shutdown()
        worker.finished.connect(worker.close_queues)
        worker.finished.connect(lambda w=worker: self._released_workers.discard(w))
        worker.finished.connect(worker.deleteLater)
        self._status("Modelo descarregado da memória; o próximo item carrega de novo.")

    def _finish_controls(self) -> None:
        self.start_btn.setEnabled(True)
        self.start_btn.setText("Iniciar transcrição")
        self.pause_btn.setEnabled(False)
        self.pause_btn.setText("Pausar")
        self.cancel_btn.setEnabled(False)
        self.pause_btn.hide()
        self.cancel_btn.hide()
        self._paused = False
        self.taskbar_progress.emit(-1.0)
        if self.worker is not None:
            self._idle_timer.start()
            self.release_btn.show()

    def shutdown(self) -> None:
        """Finaliza o worker antes de o Qt destruir a janela principal."""
        self._idle_timer.stop()
        for released in list(self._released_workers):
            if released.isRunning() and not released.wait(5000):
                released.force_stop()
                released.wait(2000)
        worker = self.worker
        if worker is not None and worker.isRunning():
            self._status("Encerrando transcrição antes de fechar o aplicativo…")
            worker.shutdown()
            if not worker.wait(5000):
                worker.force_stop()
                worker.wait(2000)
            worker.close_queues()
        mux = self.mux_worker
        if mux is not None and mux.isRunning():
            mux.cancel()
            mux.wait(3000)

    def open_output_folder(self) -> None:
        path = Path(self.output_edit.text().strip() or self.media_edit.text().strip())
        folder = path.parent if path else Path.home()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _warn(self, message: str) -> None:
        Toast.warning("Atenção", message, parent=self.window(), duration=5000)

