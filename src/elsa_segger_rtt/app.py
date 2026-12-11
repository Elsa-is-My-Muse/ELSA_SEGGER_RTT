"""ELSA_SEGGER_RTT desktop workbench, using a single Qt event loop."""

import argparse
import logging
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import __version__
from .command_panel import CommandPanel
from .connection_panel import ConnectionPanel, DeviceScan, PreferencesDialog
from .session import DisplayOptions, SessionWorker
from .settings import data_dir, default_settings, load_settings, normalize_settings, save_settings
from .terminal_view import TerminalView
from .ui_common import choice_box, configure_application
from .waveform import WaveformPanel


TITLE = 'ELSA_SEGGER_RTT'
LOGGER = logging.getLogger(__name__)
PHASES = {
    'disconnected': ('Disconnected', '#A5B5C9'), 'connecting': ('Connecting', '#F1C379'),
    'connected': ('Connected', '#7FDCAC'), 'stopping': ('Disconnecting', '#F1C379'),
    'failed': ('Connection failed', '#FFADAD'),
}


class MainWindow(QMainWindow):
    def __init__(self, directory=None, session_factory=SessionWorker, auto_scan=True, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.resize(1360, 850)
        self.setMinimumSize(1010, 650)
        self.directory = Path(directory) if directory is not None else data_dir()
        self.log_directory = self.directory / 'logs'
        self.config_path = self.directory / 'config.json'
        self._session_factory = session_factory
        self._worker = None
        self._scan = None
        self._closing = False
        self._phase = 'disconnected'
        self._channels = ()
        self._recording_requested = False
        self._record_style = False
        self._rx_bytes = self._tx_bytes = 0
        self._rate_time = monotonic()
        self._rate_bytes = 0
        startup_notice = ''
        try:
            self.settings = load_settings(self.config_path)
        except (OSError, ValueError) as error:
            self.settings = default_settings()
            startup_notice = f'Could not load settings. Using defaults. {error}'
        try:
            self.log_directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            startup_notice = str(error)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(350)
        self._save_timer.timeout.connect(self._save_preferences)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(10)
        self.connection = ConnectionPanel(self.settings)
        self.connection.mode_changed.connect(self._mode_changed)
        self.connection.refresh.clicked.connect(self.refresh_devices)
        self.connection.preferences.clicked.connect(self.open_preferences)
        self.connection.connect_button.clicked.connect(self.toggle_connection)
        root.addWidget(self.connection)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(9)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._terminal_panel(), 'Terminal')
        self.waveform = WaveformPanel(self.settings, self.log_directory, self.notify, self._dirty)
        self.tabs.addTab(self.waveform, 'Waveforms')
        self.tabs.currentChanged.connect(self._tab_changed)
        splitter.addWidget(self.tabs)
        self.commands = CommandPanel(self.settings, self.log_directory, self._submit, self._repeat,
                                     self._cancel_sends, self.notify, self._display_changed)
        command_scroll = QScrollArea()
        command_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        command_scroll.setWidgetResizable(True)
        command_scroll.setMinimumWidth(295)
        command_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        command_scroll.setWidget(self.commands)
        splitter.addWidget(command_scroll)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes((990, 335))
        root.addWidget(splitter, 1)
        self.notice = QLabel('Ready. Select a connection to begin.')
        self.notice.setObjectName('notice')
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.notice)
        self._build_status_bar()
        self._build_menus()
        self._apply_fonts()
        self._set_phase('disconnected')
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start()
        if startup_notice:
            self.notify(startup_notice, True)
        if auto_scan:
            QTimer.singleShot(0, self.refresh_devices)

    def _terminal_panel(self):
        panel = QWidget()
        root = QVBoxLayout(panel)
        root.setContentsMargins(0, 8, 0, 0)
        root.setSpacing(8)
        row = QHBoxLayout()
        mode = 'off' if not self.settings['filter_en'] else ('include' if self.settings['filter_inverse'] else 'exclude')
        self.filter_mode = choice_box({'Filter off': 'off', 'Hide matches': 'exclude', 'Keep matches': 'include'}, mode)
        self.filter_text = QLineEdit(self.settings['filter'])
        self.filter_text.setPlaceholderText('Filter terms (&&)')
        self.filter_text.setToolTip('Match any of the case-sensitive terms separated by &&. Applies to future output.')
        self.timestamps = QCheckBox('Timestamps')
        self.timestamps.setChecked(self.settings['timestamps'])
        self.follow = QCheckBox('Follow')
        self.follow.setChecked(self.settings['follow_output'])
        self.follow.setToolTip('Follow new output when scrolled to the end.')
        row.addWidget(self.filter_mode)
        row.addWidget(self.filter_text, 1)
        row.addWidget(self.timestamps)
        row.addWidget(self.follow)
        root.addLayout(row)
        self.filter_mode.currentIndexChanged.connect(self._display_changed)
        self.filter_text.textChanged.connect(self._display_changed)
        self.timestamps.toggled.connect(self._display_changed)
        self.follow.toggled.connect(self._follow_changed)
        self.filter_text.setEnabled(mode != 'off')

        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find in terminal')
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.find_next)
        self.search.textChanged.connect(self._search_changed)
        self.case_sensitive = QCheckBox('Aa')
        self.case_sensitive.setToolTip('Match case in terminal search.')
        self.case_sensitive.toggled.connect(self._search_changed)
        previous = QPushButton('Prev')
        previous.clicked.connect(lambda: self.find_next(backwards=True))
        previous.setToolTip('Find the previous match.')
        next_button = QPushButton('Next')
        next_button.clicked.connect(self.find_next)
        self.search_result = QLabel('')
        self.search_result.setObjectName('muted')
        self.search_result.setMinimumWidth(52)
        row.addWidget(self.search, 1)
        row.addWidget(self.case_sensitive)
        row.addWidget(previous)
        row.addWidget(next_button)
        row.addWidget(self.search_result)
        row.addSpacing(4)
        self.record = QPushButton('Record')
        self.record.setToolTip('Record raw receive bytes and unfiltered decoded text.')
        self.record.clicked.connect(self.toggle_recording)
        self.record.setEnabled(False)
        save = QPushButton('Save')
        save.setToolTip('Save the displayed terminal scrollback.')
        save.clicked.connect(self.save_output)
        clear = QPushButton('Clear')
        clear.clicked.connect(lambda: self.terminal.clear())
        row.addWidget(self.record)
        row.addWidget(save)
        row.addWidget(clear)
        root.addLayout(row)
        self.terminal = TerminalView()
        root.addWidget(self.terminal, 1)
        return panel

    def _build_status_bar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.state_label = QLabel('')
        self.rx_label = QLabel('RX 0 B')
        self.tx_label = QLabel('TX 0 B')
        self.rate_label = QLabel('0 B/s')
        self.record_label = QLabel('')
        self.record_label.setStyleSheet('color: #FFAAAA; font-weight: 600;')
        self.channel_button = QPushButton('RTT channels')
        self.channel_button.setEnabled(False)
        self.channel_button.clicked.connect(self.show_channels)
        bar.addWidget(self.state_label, 1)
        bar.addPermanentWidget(self.record_label)
        bar.addPermanentWidget(self.channel_button)
        bar.addPermanentWidget(self.rx_label)
        bar.addPermanentWidget(self.tx_label)
        bar.addPermanentWidget(self.rate_label)

    def _action(self, menu, text, handler, shortcut=None):
        action = QAction(text, self)
        action.triggered.connect(handler)
        if shortcut:
            action.setShortcut(shortcut)
        menu.addAction(action)
        return action

    def _build_menus(self):
        file_menu = self.menuBar().addMenu('&File')
        self.connect_action = self._action(file_menu, 'Connect / Disconnect', self.toggle_connection, 'Ctrl+D')
        self.record_action = self._action(file_menu, 'Record / Stop recording', self.toggle_recording, 'Ctrl+R')
        self._action(file_menu, 'Save terminal output', self.save_output, 'Ctrl+S')
        self._action(file_menu, 'Export waveform CSV', self.waveform.export_csv)
        self._action(file_menu, 'Open capture folder', self.open_capture_folder, 'Ctrl+O')
        file_menu.addSeparator()
        self._action(file_menu, 'Exit', self.close, 'Ctrl+Q')
        view = self.menuBar().addMenu('&View')
        self._action(view, 'Terminal', lambda: self.tabs.setCurrentIndex(0), 'Ctrl+1')
        self._action(view, 'Waveforms', lambda: self.tabs.setCurrentIndex(1), 'Ctrl+2')
        self._action(view, 'Find text', self.focus_search, 'Ctrl+F')
        self._action(view, 'Clear terminal', self.terminal.clear, 'Ctrl+L')
        self._action(view, 'Return to end', self.terminal.jump_to_end)
        tools = self.menuBar().addMenu('&Tools')
        self.refresh_action = self._action(tools, 'Refresh devices', self.refresh_devices, 'F5')
        self.settings_action = self._action(tools, 'Preferences', self.open_preferences, 'Ctrl+,')
        self.channels_action = self._action(tools, 'RTT channels', self.show_channels)
        help_menu = self.menuBar().addMenu('&Help')
        self._action(help_menu, 'Quick guide', self.show_quick_guide, 'F1')
        self._action(help_menu, 'About', self.show_about)

    def _apply_fonts(self):
        self.terminal.set_terminal_font(self.settings['font'][0], self.settings['font_size'])
        self.commands.apply_settings()

    def _dirty(self):
        self._save_timer.start()

    def _display_changed(self):
        mode = self.filter_mode.currentData()
        self.filter_text.setEnabled(mode != 'off')
        self.settings.update(filter=self.filter_text.text(), filter_en=mode != 'off', filter_inverse=mode == 'include',
                             timestamps=self.timestamps.isChecked(), follow_output=self.follow.isChecked())
        if self._worker is not None:
            self._worker.set_display(DisplayOptions.from_settings(self.settings))
        self._dirty()

    def _follow_changed(self, follow):
        self._display_changed()
        if follow:
            self.terminal.jump_to_end()

    def _save_preferences(self):
        try:
            self.settings.update(self.connection.configuration(self.settings, strict=False))
            save_settings(self.config_path, normalize_settings(self.settings))
        except (OSError, ValueError) as error:
            self.notify(f'Could not save settings. {error}', True)

    def _mode_changed(self):
        self._dirty()
        self.refresh_devices()

    def refresh_devices(self):
        if self._worker is not None or self._scan is not None:
            return
        mode = self.connection.mode.currentData()
        if mode == '3':
            self._set_phase('disconnected')
            return
        self._scan = DeviceScan(mode)
        self._scan.start()
        self._set_phase(self._phase)
        self.notify('Refreshing devices...')

    def open_preferences(self):
        if self._worker is not None or self._scan is not None:
            return
        dialog = PreferencesDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings.update(dialog.result_settings)
            self._apply_fonts()
            self.waveform.apply_settings(self.settings)
            self._save_preferences()
            self.notify('Preferences saved.')

    def toggle_connection(self):
        if self._worker is not None:
            self._worker.request_stop()
            self._set_phase('stopping')
            return
        if self._scan is not None:
            return
        try:
            self.settings.update(self.connection.configuration(self.settings))
            self._save_preferences()
            settings = normalize_settings(self.settings)
            self.waveform.clear()
            self._channels = ()
            self._recording_requested = False
            self._rx_bytes = self._tx_bytes = self._rate_bytes = 0
            self._rate_time = monotonic()
            self._update_counters()
            self._worker = self._session_factory(settings, self.log_directory)
            self._set_phase('connecting')
            self.notify('Connecting...')
            self._worker.start()
        except (OSError, ValueError, RuntimeError) as error:
            self._worker = None
            self._set_phase('failed')
            self.notify(str(error), True)

    def _set_phase(self, phase):
        self._phase = phase
        self.connection.set_phase(phase, scanning=self._scan is not None)
        caption, color = PHASES[phase]
        self.state_label.setText(f'\u25CF  {caption}')
        self.state_label.setStyleSheet(f'color: {color}; font-weight: 600;')
        connected = phase == 'connected'
        self.connect_action.setEnabled(self.connection.connect_button.isEnabled())
        self.refresh_action.setEnabled(self.connection.refresh.isEnabled())
        self.settings_action.setEnabled(self.connection.preferences.isEnabled())
        self.record.setEnabled(connected)
        self.record_action.setEnabled(connected)
        self.channel_button.setEnabled(connected and bool(self._channels))
        self.channels_action.setEnabled(self.channel_button.isEnabled())
        if not connected:
            self.commands.update_status(False, False, 0)

    def _submit(self, payload, label):
        if self._worker is None:
            raise RuntimeError('Connect a device before sending.')
        self._worker.enqueue(payload, label)
        self.notify(f'Queued {len(payload):,} bytes.')

    def _repeat(self, payload, interval):
        if self._worker is None:
            raise RuntimeError('Connect a device before sending.')
        if payload is None:
            self._worker.stop_repeat()
            self.notify('Repeat stopped. The current payload can finish sending.')
        else:
            self._worker.start_repeat(payload, interval)
            self.notify(f'Repeat started at {interval:,} ms.')

    def _cancel_sends(self):
        if self._worker is not None:
            self._worker.cancel_sends()

    def toggle_recording(self):
        if self._worker is not None and self._phase == 'connected':
            try:
                self._recording_requested = not self._recording_requested
                self._worker.set_recording(self._recording_requested)
                self.record.setEnabled(False)
                self.record_action.setEnabled(False)
            except RuntimeError as error:
                self._recording_requested = False
                self.notify(str(error), True)

    def _update_counters(self):
        self.rx_label.setText(f'RX {self._rx_bytes:,} B')
        self.tx_label.setText(f'TX {self._tx_bytes:,} B')
        now = monotonic()
        elapsed = now - self._rate_time
        if elapsed >= 0.5:
            rate = max(0, self._rx_bytes - self._rate_bytes) / elapsed
            self.rate_label.setText(f'{rate:,.0f} B/s')
            self._rate_bytes = self._rx_bytes
            self._rate_time = now
        if self._phase not in ('connected', 'connecting'):
            self.rate_label.setText('0 B/s')

    def _apply_update(self, update):
        if update.dropped_chars or update.dropped_samples:
            message = (f'Display backlog trimmed by {update.dropped_chars:,} characters and '
                       f'{update.dropped_samples:,} waveform samples.')
            self.notify(message, True)
        if update.segments:
            self.terminal.append_segments(update.segments, follow=self.follow.isChecked())
        self.waveform.append_samples(update.samples)
        self._rx_bytes = update.rx_bytes
        self._tx_bytes = update.tx_bytes
        self._channels = update.channels
        if update.phase != self._phase:
            self._set_phase(update.phase)
        self.commands.update_status(update.phase == 'connected' and update.writable,
                                    update.repeat_active, update.pending_jobs)
        self._recording_requested = update.recording_requested
        self.record.setText('Stop recording' if update.recording else 'Record')
        if self._record_style != update.recording:
            self._record_style = update.recording
            self.record.setObjectName('recording' if update.recording else '')
            self.record.style().unpolish(self.record)
            self.record.style().polish(self.record)
        self.record.setEnabled(update.phase == 'connected' and update.recording == update.recording_requested)
        self.record_action.setEnabled(self.record.isEnabled())
        self.record_label.setText('Recording' if update.recording else '')
        self.record_label.setToolTip(str(update.capture_path) if update.capture_path else '')
        for level, message in update.messages:
            self.notify(message, level in ('error', 'warning'), log=False)
        self._update_counters()

    def _poll(self):
        if self._scan is not None and not self._scan.is_alive():
            scan, self._scan = self._scan, None
            scan.join()
            self.connection.apply_devices(scan.mode, scan.devices)
            self._set_phase(self._phase)
            if scan.error:
                self.notify('Device refresh failed. ' + scan.error, True)
            else:
                self.notify(f'Found {len(scan.devices)} device(s).')
        if self._worker is not None:
            self._apply_update(self._worker.drain())
            if not self._worker.is_alive():
                self._worker.join()
                self._apply_update(self._worker.drain())
                self._worker = None
                self._set_phase(self._phase)
        self.waveform.render()
        if self._closing and self._worker is None:
            self.close()

    def notify(self, message, error=False, log=True):
        self.notice.setText(message)
        self.notice.setToolTip(message)
        self.notice.setProperty('error', error)
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        if log:
            (LOGGER.warning if error else LOGGER.info)(message)

    def _search_changed(self):
        if not self.search.text():
            self.search_result.clear()
        else:
            self.find_next(restart=True)

    def find_next(self, checked=False, backwards=False, restart=False):
        found = self.terminal.find_text(self.search.text(), backwards, self.case_sensitive.isChecked(), restart)
        self.search_result.setText('Found' if found else ('No match' if self.search.text() else ''))

    def focus_search(self):
        self.tabs.setCurrentIndex(0)
        self.search.setFocus()
        self.search.selectAll()

    def _tab_changed(self, index):
        if index == 1:
            self.waveform.render(force=True)

    def save_output(self):
        text = self.terminal.toPlainText()
        if not text:
            self.notify('There is no terminal output to save.', True)
            return
        default = self.log_directory / datetime.now().strftime('output-%Y%m%d-%H%M%S-%f.txt')
        filename, _ = QFileDialog.getSaveFileName(self, 'Save terminal output', str(default), 'Text files (*.txt)',
                                                   options=QFileDialog.Option.DontUseNativeDialog)
        if filename:
            try:
                Path(filename).write_text(text, encoding='utf-8', newline='')
                self.notify('Terminal output saved.')
            except OSError as error:
                self.notify(str(error), True)

    def open_capture_folder(self):
        try:
            self.log_directory.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_directory))):
                raise RuntimeError('Could not open the capture folder.')
        except (OSError, RuntimeError) as error:
            self.notify(str(error), True)

    def show_channels(self):
        if not self._channels:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('RTT channel descriptors')
        dialog.resize(640, 400)
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(self._channels), 4)
        table.setHorizontalHeaderLabels(('Direction', 'Channel', 'Name', 'Capacity (bytes)'))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, descriptor in enumerate(self._channels):
            for column, value in enumerate(descriptor):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        layout.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def show_quick_guide(self):
        QMessageBox.information(self, 'Quick guide',
            'Select J-Link RTT, Serial port, or Demo source and configure the connection. '
            'Use Settings for RTT channels, serial framing, and telemetry.\n\n'
            'Send text or hexadecimal commands with Ctrl+Enter. Repeat sends use a fixed payload. '
            'Use Cancel pending sends to stop queued data.\n\n'
            'Record saves raw RX bytes and unfiltered text to the local capture folder. '
            'Use Waveforms to inspect DLOG, CSV, or numeric-group samples and export data.\n\n'
            'Ctrl+F finds terminal text. Ctrl+1 and Ctrl+2 switch between views.')

    def show_about(self):
        QMessageBox.about(self, f'About {TITLE}',
                          f'{TITLE} {__version__}\n\nDesktop console for SEGGER RTT, serial communication, and live telemetry.\n\n'
                          'MIT license. Built with Qt for Python, pySerial, pylink, and pyqtgraph.')

    def closeEvent(self, event):
        if self._worker is not None:
            self._closing = True
            self._worker.request_stop()
            self._set_phase('stopping')
            self.notify('Disconnecting before exit...')
            event.ignore()
            return
        self._save_timer.stop()
        self._poll_timer.stop()
        self._save_preferences()
        event.accept()


def configure_logging(directory):
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(directory / 'application.log', maxBytes=1_048_576,
                                      backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
        logging.basicConfig(level=logging.INFO, handlers=[handler])
    except OSError:
        logging.basicConfig(level=logging.INFO)


def main():
    parser = argparse.ArgumentParser(description='SEGGER RTT and serial desktop console')
    parser.add_argument('--demo', action='store_true', help='Connect the synthetic telemetry source at startup.')
    options = parser.parse_args()
    application = QApplication([sys.argv[0]])
    application.setApplicationName(TITLE)
    configure_application(application)
    configure_logging(data_dir() / 'logs')
    window = MainWindow(auto_scan=not options.demo)
    window.show()
    if options.demo:
        window.connection.mode.setCurrentIndex(window.connection.mode.findData('3'))
        QTimer.singleShot(0, window.toggle_connection)
    return application.exec()
