"""Command editing, typed history, reusable presets, and send controls."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)

from .commands import LINE_ENDINGS, MAX_SEND_BYTES, parse_tx
from .ui_common import choice_box, field


class CommandPanel(QFrame):
    def __init__(self, settings, directory, submit, repeat, cancel, notify, dirty, parent=None):
        super().__init__(parent)
        self.setObjectName('card')
        self._settings = settings
        self._directory = directory
        self._submit = submit
        self._repeat = repeat
        self._cancel = cancel
        self._notify = notify
        self._dirty = dirty
        self._repeating = False
        self._history_index = -1
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(7)
        heading = QHBoxLayout()
        title = QLabel('Commands')
        title.setObjectName('heading')
        heading.addWidget(title)
        heading.addStretch()
        self.queue_status = QLabel('')
        self.queue_status.setObjectName('muted')
        heading.addWidget(self.queue_status)
        root.addLayout(heading)
        options = QHBoxLayout()
        self.mode = choice_box({'Text': 'Text', 'Hex': 'Hex'}, settings['tx_mode'])
        self.ending = choice_box(LINE_ENDINGS, settings['line_break'])
        options.addWidget(field('TX FORMAT', self.mode), 1)
        options.addWidget(field('LINE ENDING', self.ending), 1)
        root.addLayout(options)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText('Enter a command or hexadecimal bytes')
        self.editor.setMinimumHeight(96)
        self.editor.setMaximumHeight(126)
        self.editor.document().setDocumentMargin(8)
        root.addWidget(self.editor)
        self.strip = QCheckBox('Strip annotations')
        self.strip.setToolTip('Text mode removes parenthesized annotations and trims outer whitespace.')
        self.strip.setChecked(settings['strip_annotations'])
        self.echo = QCheckBox('Show TX')
        self.echo.setToolTip('Display a preview after a payload has been accepted by the driver.')
        self.echo.setChecked(settings['tx_echo'])
        flags = QHBoxLayout()
        flags.addWidget(self.strip)
        flags.addStretch()
        flags.addWidget(self.echo)
        root.addLayout(flags)
        send_row = QHBoxLayout()
        self.send = QPushButton('Send')
        self.send.setObjectName('primary')
        self.send.setToolTip('Send the current command (Ctrl+Enter).')
        self.send.clicked.connect(self.send_command)
        self.send_file = QPushButton('Send file')
        self.send_file.setToolTip('Send a file byte for byte, with no text processing (up to 1 MiB).')
        self.send_file.clicked.connect(self._send_file)
        send_row.addWidget(self.send, 1)
        send_row.addWidget(self.send_file, 1)
        root.addLayout(send_row)
        repeat_row = QHBoxLayout()
        self.interval = QSpinBox()
        self.interval.setRange(50, 600_000)
        self.interval.setValue(settings['repeat_interval_ms'])
        self.interval.setSuffix(' ms')
        self.interval.setSingleStep(50)
        self.repeat_button = QPushButton('Start repeat')
        self.repeat_button.setToolTip('Repeat the current payload. Stop repeat prevents future repetitions.')
        self.repeat_button.clicked.connect(self._toggle_repeat)
        repeat_row.addWidget(self.interval, 1)
        repeat_row.addWidget(self.repeat_button, 1)
        root.addWidget(QLabel('Repeat interval'))
        root.addLayout(repeat_row)
        self.cancel_button = QPushButton('Cancel pending sends')
        self.cancel_button.clicked.connect(self._cancel)
        root.addWidget(self.cancel_button)

        root.addSpacing(2)
        label = QLabel('History')
        label.setObjectName('heading')
        root.addWidget(label)
        self.history = QComboBox()
        self.history.setMinimumContentsLength(15)
        self.history.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.history.activated.connect(self._load_history)
        root.addWidget(self.history)
        hint = QLabel('Ctrl+Up / Ctrl+Down to recall')
        hint.setObjectName('muted')
        hint.setWordWrap(True)
        root.addWidget(hint)
        self._refresh_history()

        root.addSpacing(2)
        label = QLabel('Presets')
        label.setObjectName('heading')
        root.addWidget(label)
        self.presets = QComboBox()
        self.presets.setMinimumContentsLength(15)
        self.presets.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.presets.activated.connect(self._load_preset)
        root.addWidget(self.presets)
        preset_row = QHBoxLayout()
        save_preset = QPushButton('Save preset')
        save_preset.clicked.connect(self._save_preset)
        self.remove_preset = QPushButton('Remove')
        self.remove_preset.clicked.connect(self._remove_preset)
        preset_row.addWidget(save_preset, 1)
        preset_row.addWidget(self.remove_preset)
        root.addLayout(preset_row)
        root.addStretch()
        self._refresh_presets()
        self.mode.currentIndexChanged.connect(self._changed)
        self.ending.currentIndexChanged.connect(self._changed)
        self.strip.toggled.connect(self._changed)
        self.echo.toggled.connect(self._changed)
        self.interval.valueChanged.connect(self._changed)
        self._shortcuts = []
        for key, action in (('Ctrl+Return', self.send_command), ('Ctrl+Enter', self.send_command),
                            ('Ctrl+Up', lambda: self._recall(1)), ('Ctrl+Down', lambda: self._recall(-1))):
            shortcut = QShortcut(QKeySequence(key), self.editor)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(action)
            self._shortcuts.append(shortcut)
        self.apply_settings()
        self.update_status(False, False, 0)
        self.ending.setEnabled(settings['tx_mode'] == 'Text')
        self.strip.setEnabled(settings['tx_mode'] == 'Text')

    def apply_settings(self):
        font = QFont(self._settings['font'][0], self._settings['font_size'])
        font.setStyleHint(QFont.StyleHint.Monospace)
        family = font.family().replace('"', '')
        self.editor.setStyleSheet(f'QPlainTextEdit {{ font-family: "{family}"; font-size: {font.pointSize()}pt; }}')
        self.editor.setFont(font)

    def _changed(self):
        mode = self.mode.currentData()
        self.ending.setEnabled(mode == 'Text')
        self.strip.setEnabled(mode == 'Text')
        self._settings.update(tx_mode=mode, line_break=self.ending.currentData(),
                              strip_annotations=self.strip.isChecked(), tx_echo=self.echo.isChecked(),
                              repeat_interval_ms=self.interval.value())
        self._dirty()

    def _command(self):
        return {'text': self.editor.toPlainText(), 'mode': self.mode.currentData(),
                'ending': self.ending.currentData(), 'strip_annotations': self.strip.isChecked()}

    def _payload(self, command):
        payload = parse_tx(command['text'], command['mode'], command['ending'], command['strip_annotations'])
        if not payload:
            raise ValueError('Enter a nonempty command or bytes to send.')
        return payload

    def send_command(self):
        if not self.send.isEnabled():
            return
        try:
            command = self._command()
            payload = self._payload(command)
            self._submit(payload, 'Command')
            self._remember(command)
        except (OSError, ValueError, RuntimeError) as error:
            self._notify(str(error), True)

    def _send_file(self):
        filename, _ = QFileDialog.getOpenFileName(self, 'Send file as raw bytes', str(self._directory), 'All files (*)',
                                                  options=QFileDialog.Option.DontUseNativeDialog)
        if filename:
            try:
                path = Path(filename)
                with path.open('rb') as stream:
                    payload = stream.read(MAX_SEND_BYTES + 1)
                if not 0 < len(payload) <= MAX_SEND_BYTES:
                    raise ValueError('Choose a nonempty file up to 1 MiB.')
                self._submit(payload, f'File {path.name}')
            except (OSError, ValueError, RuntimeError) as error:
                self._notify(str(error), True)

    def _toggle_repeat(self):
        try:
            if self._repeating:
                self._repeat(None, 0)
            else:
                command = self._command()
                self._repeat(self._payload(command), self.interval.value())
                self._remember(command)
        except (ValueError, RuntimeError) as error:
            self._notify(str(error), True)

    def _remember(self, command):
        if len(command['text']) <= 65_536:
            self._settings['command_history'] = [command] + [item for item in self._settings['command_history']
                                                            if item != command][:29]
            self._refresh_history()
            self._dirty()

    def _refresh_history(self):
        self.history.clear()
        self.history.addItem('Recent commands', None)
        for command in self._settings['command_history']:
            preview = command['text'].replace('\n', ' ').strip()[:65] or '(empty text)'
            self.history.addItem(f"[{command['mode']}] {preview}", command)
        self._history_index = -1

    def _load_history(self, index):
        command = self.history.itemData(index)
        if command is not None:
            self._history_index = index - 1
            self._load_command(command)

    def _recall(self, delta):
        count = self.history.count() - 1
        if count:
            self._history_index = (self._history_index + delta) % count
            self.history.setCurrentIndex(self._history_index + 1)
            self._load_history(self._history_index + 1)

    def _load_command(self, command):
        self.editor.setPlainText(command['text'])
        self.mode.setCurrentIndex(self.mode.findData(command['mode']))
        self.ending.setCurrentIndex(self.ending.findData(command['ending']))
        self.strip.setChecked(command['strip_annotations'])
        self.editor.setFocus()

    def _refresh_presets(self, selected=None):
        self.presets.clear()
        self.presets.addItem('Saved commands', None)
        for preset in self._settings['command_presets']:
            self.presets.addItem(preset['name'], preset)
            if preset['name'] == selected:
                self.presets.setCurrentIndex(self.presets.count() - 1)
        self.remove_preset.setEnabled(self.presets.currentIndex() > 0)

    def _load_preset(self, index):
        preset = self.presets.itemData(index)
        self.remove_preset.setEnabled(preset is not None)
        if preset is not None:
            self._load_command(preset)

    def _save_preset(self):
        command = self._command()
        try:
            self._payload(command)
            if len(command['text']) > 65_536:
                raise ValueError('A preset can contain up to 65536 characters.')
        except ValueError as error:
            self._notify(str(error), True)
            return
        previous = self.presets.currentData()
        name, accepted = QInputDialog.getText(self, 'Save command preset', 'Preset name',
                                              text=previous['name'] if previous else command['text'][:32].strip())
        if not accepted:
            return
        name = name.strip()
        if not 0 < len(name) <= 100:
            self._notify('Enter a preset name of 1 to 100 characters.', True)
            return
        presets = self._settings['command_presets']
        existing = next((index for index, preset in enumerate(presets) if preset['name'] == name), None)
        preset = {'name': name, **command}
        if existing is not None:
            answer = QMessageBox.question(self, 'Replace preset', f'Replace the saved command "{name}"?')
            if answer != QMessageBox.StandardButton.Yes:
                return
            presets[existing] = preset
        elif len(presets) < 32:
            presets.append(preset)
        else:
            self._notify('Remove a preset before saving another. The limit is 32.', True)
            return
        self._refresh_presets(name)
        self._dirty()
        self._notify('Preset saved.', False)

    def _remove_preset(self):
        preset = self.presets.currentData()
        if preset is not None:
            self._settings['command_presets'] = [item for item in self._settings['command_presets']
                                                if item['name'] != preset['name']]
            self._refresh_presets()
            self._dirty()

    def update_status(self, writable, repeating, queued):
        self._repeating = repeating
        self.send.setEnabled(writable)
        self.send_file.setEnabled(writable)
        self.repeat_button.setEnabled(writable)
        self.repeat_button.setText('Stop repeat' if repeating else 'Start repeat')
        self.interval.setEnabled(not repeating)
        self.cancel_button.setEnabled(writable and (repeating or queued > 0))
        self.queue_status.setText(f'{queued} queued' if queued else '')
