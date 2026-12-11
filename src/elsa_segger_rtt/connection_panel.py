"""Editable connection controls, asynchronous device discovery, and preferences."""

import math
from threading import Thread

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont, QIntValidator
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFontComboBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from .commands import RX_MODES, parse_rtt_range, trace_names
from .jlink import probe_serial_numbers
from .serial_port import SERIAL_DATA_BITS, SERIAL_FLOW_CONTROL, SERIAL_PARITIES, SERIAL_STOP_BITS, port_names
from .ui_common import choice_box, editable_box, field


TRANSPORTS = {'J-Link RTT': '1', 'Serial port': '2', 'Demo source': '3'}
TELEMETRY_FORMATS = {'Legacy DLOG': 'dlog', 'Numeric CSV': 'csv', 'Numeric groups': 'groups', 'Disabled': 'off'}


class DeviceScan(Thread):
    def __init__(self, mode):
        super().__init__(name='device-scan', daemon=True)
        self.mode = mode
        self.devices = []
        self.error = None

    def run(self):
        try:
            if self.mode == '1':
                self.devices = probe_serial_numbers()
            elif self.mode == '2':
                self.devices = port_names()
        except Exception as error:
            self.error = str(error)


class ConnectionPanel(QFrame):
    mode_changed = Signal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setObjectName('card')
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)
        self.mode = choice_box(TRANSPORTS, settings['hw_sel'])
        self.mode.setMinimumWidth(113)
        root.addWidget(field('CONNECTION', self.mode))
        self.pages = QStackedWidget()
        self.probe = editable_box(['Automatic'], settings['jk_probe_serial'] or 'Automatic')
        self.probe.setMinimumWidth(105)
        self.probe.lineEdit().setMaxLength(20)
        self.target = editable_box(settings['jk_chip'], settings['jk_chip'][0])
        self.target.setMinimumWidth(132)
        self.target.setMaximumWidth(320)
        self.target.lineEdit().setMaxLength(100)
        self.speed = QSpinBox()
        self.speed.setRange(5, 12000)
        self.speed.setValue(settings['jk_speed'])
        self.speed.setMaximumWidth(110)
        self._add_page((('PROBE', self.probe), ('TARGET DEVICE', self.target), ('SPEED (kHz)', self.speed)))
        self.port = editable_box([settings['ser_com']] if settings['ser_com'] else [], settings['ser_com'])
        self.port.lineEdit().setPlaceholderText('Select port')
        self.port.lineEdit().setMaxLength(128)
        self.port.setMinimumWidth(135)
        self.baud = editable_box(settings['ser_baud'], settings['ser_baud'][0])
        self.baud.lineEdit().setValidator(QIntValidator(1, 20_000_000, self.baud))
        self.baud.setMinimumWidth(105)
        self._add_page((('PORT', self.port), ('BAUD RATE', self.baud)))
        demo = QWidget()
        demo_layout = QVBoxLayout(demo)
        demo_layout.setContentsMargins(4, 0, 4, 0)
        demo_hint = QLabel('Synthetic telemetry and local byte echo')
        demo_hint.setObjectName('muted')
        demo_layout.addWidget(demo_hint)
        self.pages.addWidget(demo)
        root.addWidget(self.pages, 1)
        self.rx_mode = choice_box(RX_MODES, settings['char_format'])
        root.addWidget(field('RX FORMAT', self.rx_mode))
        self.refresh = QPushButton('Refresh')
        self.refresh.setToolTip('Refresh the device list (F5).')
        self.preferences = QPushButton('Settings')
        self.connect_button = QPushButton('Connect')
        self.connect_button.setMinimumWidth(114)
        self.connect_button.setObjectName('primary')
        for button in (self.refresh, self.preferences, self.connect_button):
            column = QVBoxLayout()
            column.addStretch()
            column.addWidget(button)
            root.addLayout(column)
        self.pages.setCurrentIndex(self.mode.currentIndex())
        self.mode.currentIndexChanged.connect(self._change_mode)

    def _add_page(self, fields):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        for label, control in fields:
            layout.addWidget(field(label, control), 1)
        self.pages.addWidget(page)

    def _change_mode(self):
        self.pages.setCurrentIndex(self.mode.currentIndex())
        self.mode_changed.emit()

    def configuration(self, settings, strict=True):
        result = settings.copy()
        mode = self.mode.currentData()
        result['hw_sel'] = mode
        result['char_format'] = self.rx_mode.currentData()
        chip = self.target.currentText().strip()
        if chip:
            result['jk_chip'] = [chip] + [item for item in settings['jk_chip'] if item != chip][:29]
        elif strict and mode == '1':
            raise ValueError('Enter a J-Link target device.')
        result['jk_speed'] = self.speed.value()
        probe = self.probe.currentText().strip()
        if probe.casefold() == 'automatic' or not probe:
            result['jk_probe_serial'] = ''
        elif probe.isascii() and probe.isdecimal() and len(probe) <= 10 and 0 < int(probe) < 2**32:
            result['jk_probe_serial'] = probe
        elif strict and mode == '1':
            raise ValueError('Enter a numeric J-Link serial number or select Automatic.')
        port = self.port.currentText().strip()
        result['ser_com'] = port
        if not port and strict and mode == '2':
            raise ValueError('Select or enter a serial port.')
        baud_text = self.baud.currentText().strip()
        if baud_text.isascii() and baud_text.isdecimal() and len(baud_text) <= 8 and 0 < int(baud_text) <= 20_000_000:
            baud = int(baud_text)
            result['ser_baud'] = [baud] + [item for item in settings['ser_baud'] if item != baud][:9]
        elif strict and mode == '2':
            raise ValueError('Enter a baud rate between 1 and 20000000.')
        return result

    def apply_devices(self, mode, devices):
        if mode == '1':
            box, items = self.probe, ['Automatic', *devices]
        else:
            box, items = self.port, devices
        current = box.currentText()
        box.clear()
        box.addItems(items)
        if current:
            box.setCurrentText(current)
        elif items:
            box.setCurrentIndex(0)

    def set_phase(self, phase, scanning=False):
        active = phase in ('connecting', 'connected', 'stopping')
        self.mode.setEnabled(not active and not scanning)
        self.pages.setEnabled(not active and not scanning)
        self.rx_mode.setEnabled(not active)
        self.preferences.setEnabled(not active and not scanning)
        self.refresh.setEnabled(not active and not scanning and self.mode.currentData() != '3')
        self.refresh.setText('Scanning...' if scanning else 'Refresh')
        self.connect_button.setText({'connecting': 'Cancel', 'connected': 'Disconnect',
                                     'stopping': 'Disconnecting...'}.get(phase, 'Connect'))
        self.connect_button.setEnabled(not scanning and phase != 'stopping')


class PreferencesDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Preferences')
        self.resize(600, 465)
        self._settings = settings
        self.result_settings = None
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        page, form = self._page()
        self.interface = choice_box({'SWD': 'SWD', 'JTAG': 'JTAG'}, settings['jk_interface'])
        self.reset = QCheckBox('Reset the target after connecting')
        self.reset.setChecked(settings['jk_con_reset'])
        self.address = QLineEdit(' '.join(settings['rtt_block_address']).strip())
        self.address.setPlaceholderText('Automatic, or 0x20000000 [0x1000]')
        self.address.setToolTip('Leave empty for automatic RTT discovery. Enter an exact address or a start and size.')
        self.rx_channel = QSpinBox()
        self.rx_channel.setRange(0, 2**31 - 1)
        self.rx_channel.setValue(settings['rtt_rx_channel'])
        self.tx_channel = QSpinBox()
        self.tx_channel.setRange(-1, 2**31 - 1)
        self.tx_channel.setSpecialValueText('Receive only')
        self.tx_channel.setValue(-1 if settings['rtt_tx_channel'] is None else settings['rtt_tx_channel'])
        form.addRow('Interface', self.interface)
        form.addRow('Target reset', self.reset)
        form.addRow('RTT address / range', self.address)
        form.addRow('RX channel (up)', self.rx_channel)
        form.addRow('TX channel (down)', self.tx_channel)
        tabs.addTab(page, 'J-Link')

        page, form = self._page()
        self.data_bits = choice_box(SERIAL_DATA_BITS, settings['ser_data_bits'])
        self.parity = choice_box(SERIAL_PARITIES, settings['ser_parity'])
        self.stop_bits = choice_box(SERIAL_STOP_BITS, settings['ser_stop_bits'])
        self.flow = choice_box(SERIAL_FLOW_CONTROL, settings['ser_flow_control'])
        self.dtr = QCheckBox('Assert DTR')
        self.rts = QCheckBox('Assert RTS')
        self.dtr.setChecked(settings['ser_dtr'])
        self.rts.setChecked(settings['ser_rts'])
        form.addRow('Data bits', self.data_bits)
        form.addRow('Parity', self.parity)
        form.addRow('Stop bits', self.stop_bits)
        form.addRow('Flow control', self.flow)
        form.addRow('Initial DTR', self.dtr)
        form.addRow('Initial RTS', self.rts)
        tabs.addTab(page, 'Serial')

        page, form = self._page()
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont(settings['font'][0]))
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 32)
        self.font_size.setValue(settings['font_size'])
        self.escaped_newlines = QCheckBox('Interpret \\n in UTF-8 output as a newline')
        self.escaped_newlines.setChecked(settings['rx_escaped_newlines'])
        form.addRow('Terminal font', self.font)
        form.addRow('Font size (pt)', self.font_size)
        form.addRow('UTF-8 decoding', self.escaped_newlines)
        tabs.addTab(page, 'Terminal')

        page, form = self._page()
        self.format = choice_box(TELEMETRY_FORMATS, settings['telemetry_format'])
        self.names = QLineEdit(settings['curves_name'])
        self.names.setToolTip('Enter one to eight distinct names separated by &&.')
        self.y_label = QLineEdit(settings['y_label_text'])
        self.y_min = QLineEdit(str(settings['y_range'][0]))
        self.y_max = QLineEdit(str(settings['y_range'][1]))
        form.addRow('Packet format', self.format)
        form.addRow('Trace names (&&)', self.names)
        form.addRow('Y-axis label', self.y_label)
        form.addRow('Manual Y minimum', self.y_min)
        form.addRow('Manual Y maximum', self.y_max)
        tabs.addTab(page, 'Telemetry')
        self.error = QLabel('')
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color: #FFAAAA;')
        root.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _page(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(10, 18, 10, 12)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return page, form

    def accept(self):
        try:
            start, size = parse_rtt_range(self.address.text())
            address = ['', ''] if start is None else [f'0x{start:08X}', f'0x{size:X}' if size else '']
            names = trace_names(self.names.text())
            if not 1 <= len(names) <= 8 or len(names) != len(set(names)) or any(len(name) > 32 for name in names):
                raise ValueError('Enter one to eight distinct trace names, each up to 32 characters.')
            limits = [float(self.y_min.text()), float(self.y_max.text())]
            if not all(math.isfinite(value) and abs(value) <= 1e100 for value in limits) or limits[0] >= limits[1]:
                raise ValueError('Enter finite Y-axis limits with minimum less than maximum.')
        except ValueError as error:
            self.error.setText(str(error))
            return
        family = self.font.currentFont().family()
        self.result_settings = dict(
            self._settings, jk_interface=self.interface.currentData(), jk_con_reset=self.reset.isChecked(),
            rtt_block_address=address, rtt_rx_channel=self.rx_channel.value(),
            rtt_tx_channel=None if self.tx_channel.value() == -1 else self.tx_channel.value(),
            ser_data_bits=self.data_bits.currentData(), ser_parity=self.parity.currentData(),
            ser_stop_bits=self.stop_bits.currentData(), ser_flow_control=self.flow.currentData(),
            ser_dtr=self.dtr.isChecked(), ser_rts=self.rts.isChecked(),
            font=[family] + [name for name in self._settings['font'] if name != family][:29],
            font_size=self.font_size.value(), rx_escaped_newlines=self.escaped_newlines.isChecked(),
            telemetry_format=self.format.currentData(), curves_name='&&'.join(names),
            y_label_text=self.y_label.text().strip() or 'Value', y_range=limits,
        )
        super().accept()
