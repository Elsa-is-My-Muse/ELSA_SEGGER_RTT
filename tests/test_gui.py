"""Exercise the normal Qt window with simulated hardware and real loopback I/O."""

import csv
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pylink
import serial
from PySide6.QtWidgets import QApplication

from elsa_segger_rtt.app import MainWindow
from elsa_segger_rtt.settings import load_settings
from elsa_segger_rtt.terminal_view import MAX_RENDERED_LINE_CHARS, TerminalView
from elsa_segger_rtt.ui_common import configure_application


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        configure_application(cls.application)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.window = MainWindow(self.directory, auto_scan=False)
        self.window.show()
        self.addCleanup(self.close_window)

    def wait_for(self, predicate, timeout=4):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            self.application.processEvents()
            if predicate():
                return
            sleep(0.01)
        self.fail('The window did not reach the expected state.')

    def close_window(self):
        self.window.close()
        self.wait_for(lambda: self.window._worker is None)
        self.application.processEvents()
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def connect_mode(self, mode):
        self.window.connection.mode.setCurrentIndex(self.window.connection.mode.findData(mode))
        self.wait_for(lambda: self.window._scan is None)
        self.window.connection.connect_button.click()
        self.wait_for(lambda: self.window._phase == 'connected')

    def test_demo_sends_searches_records_and_exports(self):
        window = self.window
        self.connect_mode('3')
        self.wait_for(lambda: len(window.waveform._buffer) >= 3)
        window.search.setText('Demo source connected')
        self.assertEqual(window.search_result.text(), 'Found')
        window.record.click()
        self.wait_for(lambda: window.record_label.text() == 'Recording')
        window.commands.mode.setCurrentIndex(window.commands.mode.findData('Hex'))
        window.commands.editor.setPlainText('00 41 FF')
        window.commands.send.click()
        self.wait_for(lambda: window._tx_bytes == 3 and 'A\u00ff' in window.terminal.toPlainText())
        window.record.click()
        self.wait_for(lambda: window.record_label.text() == '' and window.record.isEnabled())
        raw, = window.log_directory.glob('capture-*.bin')
        self.assertIn(b'\x00A\xff', raw.read_bytes())
        window.tabs.setCurrentIndex(1)
        window.waveform.pause.setChecked(True)
        frozen_count = len(window.waveform._frozen)
        self.wait_for(lambda: len(window.waveform._buffer) > frozen_count)
        self.assertEqual(len(window.waveform._frozen), frozen_count)
        output = self.directory / 'samples.csv'
        with patch('elsa_segger_rtt.waveform.QFileDialog.getSaveFileName', return_value=(str(output), '')):
            window.waveform.export_csv()
        with output.open(encoding='utf-8', newline='') as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ['time_s', 'X', 'Y', 'Z'])
        self.assertEqual(len(rows), frozen_count + 1)
        window.waveform.pause.setChecked(False)
        window.connection.connect_button.click()
        self.wait_for(lambda: window._worker is None)
        self.assertFalse(window.commands.send.isEnabled())
        window._save_preferences()
        history = load_settings(window.config_path)['command_history']
        self.assertEqual((history[0]['text'], history[0]['mode']), ('00 41 FF', 'Hex'))

    def test_serial_loopback_preserves_text_payload(self):
        port = serial.serial_for_url('loop://', do_not_open=True, timeout=0, write_timeout=1)
        window = self.window
        with patch('elsa_segger_rtt.connection_panel.port_names', return_value=['loop://']), \
                patch('elsa_segger_rtt.serial_port.serial.Serial', return_value=port):
            self.connect_mode('2')
            command = '  echo (value)  '
            window.commands.strip.setChecked(False)
            window.commands.editor.setPlainText(command)
            window.commands.ending.setCurrentIndex(window.commands.ending.findData('\r\n'))
            window.commands.send.click()
            self.wait_for(lambda: window._rx_bytes == len(command) + 2)
            self.assertEqual(window._tx_bytes, len(command) + 2)
            self.assertEqual(window.terminal.toPlainText(), command + '\n')
            window.connection.connect_button.click()
            self.wait_for(lambda: window._worker is None)
        self.assertFalse(port.is_open)

    def test_rtt_probe_routes_and_completes_short_writes(self):
        probe = Mock(spec=pylink.JLink)
        probe.opened.return_value = True
        probe.rtt_get_num_up_buffers.return_value = 1
        probe.rtt_get_num_down_buffers.return_value = 1
        probe.rtt_get_buf_descriptor.return_value = Mock(SizeOfBuffer=5, acName=b'Terminal')
        probe.rtt_read.side_effect = lambda *_: []
        accepted = bytearray()

        def write(channel, data):
            self.assertEqual(channel, 0)
            chunk = data[:3]
            accepted.extend(chunk)
            return len(chunk)

        probe.rtt_write.side_effect = write
        with patch('elsa_segger_rtt.jlink.pylink.JLink', return_value=probe):
            self.connect_mode('1')
            self.assertTrue(self.window.channel_button.isEnabled())
            self.window.commands.editor.setPlainText('0123456789')
            self.window.commands.send.click()
            self.wait_for(lambda: self.window._tx_bytes == 11)
            self.assertEqual(bytes(accepted), b'0123456789\n')
            self.window.connection.connect_button.click()
            self.wait_for(lambda: self.window._worker is None)
        probe.rtt_stop.assert_called_once()
        probe.close.assert_called_once()

    def test_command_preset_restores_send_options(self):
        panel = self.window.commands
        panel.editor.setPlainText('A5 FF')
        panel.mode.setCurrentIndex(panel.mode.findData('Hex'))
        panel.strip.setChecked(False)
        with patch('elsa_segger_rtt.command_panel.QInputDialog.getText', return_value=('Sample', True)):
            panel._save_preset()
        panel.editor.setPlainText('changed')
        panel.mode.setCurrentIndex(panel.mode.findData('Text'))
        panel._load_preset(1)
        self.assertEqual(panel.editor.toPlainText(), 'A5 FF')
        self.assertEqual(panel.mode.currentData(), 'Hex')
        self.assertFalse(panel.strip.isChecked())
        panel._remove_preset()
        self.assertEqual(panel.presets.count(), 1)

    def test_terminal_limits_and_search(self):
        view = TerminalView()
        self.addCleanup(view.close)
        with patch('elsa_segger_rtt.terminal_view.MAX_DISPLAY_CHARS', 10_000):
            view.append_segments([('x' * 20_000, None), ('\nmatch\nmatch again', '#70C99C')])
        self.assertLessEqual(view.document().characterCount(), 10_001)
        self.assertLessEqual(max(map(len, view.toPlainText().split('\n'))), MAX_RENDERED_LINE_CHARS)
        self.assertTrue(view.find_text('match'))
        self.assertEqual(view.textCursor().selectedText(), 'match')
        self.assertTrue(view.find_text('MATCH', backwards=True))
        self.assertFalse(view.find_text('MATCH', case_sensitive=True))
        view.clear()
        view.append_segments([('ready> ', None)])
        self.assertEqual(view.toPlainText(), 'ready> ')
