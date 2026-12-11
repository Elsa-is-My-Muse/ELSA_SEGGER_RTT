"""Hardware-free tests for RTT channel routing and serial configuration."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import pylink
import serial

from elsa_segger_rtt.jlink import CONTROL_BLOCK_NOT_FOUND, JLinkTransport
from elsa_segger_rtt.serial_port import SerialTransport
from elsa_segger_rtt.settings import load_settings, save_settings
from elsa_segger_rtt.transport import READ_BYTES


class RTTTests(unittest.TestCase):
    def setUp(self):
        self.probe = Mock(spec=pylink.JLink)
        self.probe.opened.return_value = True
        self.probe.rtt_get_num_up_buffers.return_value = 3
        self.probe.rtt_get_num_down_buffers.return_value = 2
        self.probe.rtt_get_buf_descriptor.return_value.SizeOfBuffer = 64
        probe_factory = patch('elsa_segger_rtt.jlink.pylink.JLink', return_value=self.probe)
        probe_factory.start()
        self.addCleanup(probe_factory.stop)
        self.transport = JLinkTransport(Mock(), Mock())

    def test_selected_channels_speed_and_short_write(self):
        self.probe.rtt_read.return_value = list(b'prompt> ')
        self.probe.rtt_write.return_value = 2
        self.transport.hw_open(speed=1200, rx_channel=2, tx_channel=1)
        self.probe.connect.assert_called_once_with('Cortex-M4', speed=1200)
        self.assertEqual(self.probe.rtt_get_buf_descriptor.call_args_list, [call(2, up=True), call(1, up=False)])
        self.transport.hw_read()
        self.probe.rtt_read.assert_called_once_with(2, READ_BYTES)
        self.assertEqual(self.transport.read_output(), 'prompt> ')
        self.assertEqual(self.transport.hw_write(b'abc'), 2)
        self.probe.rtt_write.assert_called_once_with(1, b'abc')

    def test_receive_only_works_without_down_buffers(self):
        self.probe.rtt_get_num_down_buffers.return_value = 0
        self.transport.hw_open(tx_channel=None)
        self.assertTrue(self.transport.hw_is_open())
        self.probe.rtt_get_buf_descriptor.assert_called_once_with(0, up=True)
        with self.assertRaisesRegex(RuntimeError, 'Set an RTT TX channel'):
            self.transport.hw_write(b'abc')
        self.probe.rtt_write.assert_not_called()

    def test_unconfigured_channel_closes_probe(self):
        self.probe.rtt_get_buf_descriptor.return_value.SizeOfBuffer = 0
        with self.assertRaisesRegex(RuntimeError, 'channel 1 is not configured'):
            self.transport.hw_open(rx_channel=1)
        self.assertFalse(self.transport.hw_is_open())
        self.probe.rtt_stop.assert_called_once()
        self.probe.close.assert_called_once()

    def test_waits_for_control_block_before_checking_channels(self):
        error = pylink.errors.JLinkRTTException(CONTROL_BLOCK_NOT_FOUND)
        self.probe.rtt_get_num_up_buffers.side_effect = [error, 0, 1]
        with patch('elsa_segger_rtt.jlink.sleep'):
            self.transport.hw_open()
        self.assertEqual(self.probe.rtt_get_num_up_buffers.call_count, 3)

    def test_control_block_timeout_closes_probe(self):
        self.probe.rtt_get_num_up_buffers.return_value = 0
        with patch('elsa_segger_rtt.jlink.DISCOVERY_TIMEOUT_S', 0):
            with self.assertRaisesRegex(RuntimeError, 'RTT control block was not found'):
                self.transport.hw_open()
        self.probe.rtt_stop.assert_called_once()
        self.probe.close.assert_called_once()

    def test_manual_search_finds_marker_across_chunks(self):
        memory = b'\x00' * 12 + b'SEGGER RTT' + b'\x00' * 10
        self.probe.memory_read32.side_effect = [
            [int.from_bytes(memory[index:index + 4], 'little') for index in range(start, start + 16, 4)]
            for start in (0, 16)
        ]
        with patch('elsa_segger_rtt.jlink.SCAN_CHUNK_BYTES', 16):
            self.transport.hw_open(start_address=0x20000000, range_size=32)
        self.probe.rtt_start.assert_called_once_with(0x2000000C)

    def test_probe_selection_interface_and_capacity_limit(self):
        self.transport.hw_open(probe_serial=123456, interface='JTAG', start_address=0x20000000)
        self.probe.open.assert_called_once_with(serial_no=123456)
        self.probe.set_tif.assert_called_once_with(pylink.enums.JLinkInterfaces.JTAG)
        self.probe.rtt_start.assert_called_once_with(0x20000000)
        self.probe.memory_read32.assert_not_called()
        self.probe.rtt_write.return_value = 63
        self.assertEqual(self.transport.hw_write(b'x' * 100), 63)
        self.probe.rtt_write.assert_called_once_with(0, b'x' * 63)

    def test_cancelled_range_search_closes_probe(self):
        cancelled = Mock(side_effect=[False, False, True])
        with self.assertRaisesRegex(RuntimeError, 'Connection cancelled'):
            self.transport.hw_open(start_address=0x20000000, range_size=32, cancelled=cancelled)
        self.probe.rtt_start.assert_not_called()
        self.probe.close.assert_called_once()


class SerialTests(unittest.TestCase):
    def test_configured_framing_and_loopback(self):
        port = serial.serial_for_url('loop://', do_not_open=True, timeout=0, write_timeout=1)
        with patch('elsa_segger_rtt.serial_port.serial.Serial', return_value=port):
            transport = SerialTransport(Mock(), Mock(), char_format='hex')
        self.addCleanup(transport.hw_close)
        transport.hw_open('loop://', baud=9600, data_bits=7, parity='E', stop_bits=2, flow_control='rtscts')
        self.assertEqual((port.baudrate, port.bytesize, port.parity, port.stopbits), (9600, 7, 'E', 2))
        self.assertTrue(port.rtscts)
        self.assertFalse(port.xonxoff)
        self.assertEqual(transport.hw_write(b'\x01\x02\x03'), 3)
        transport.hw_read()
        self.assertEqual(transport.read_output(), ' 01 02 03\n')

    def test_write_timeout_reports_unknown_progress(self):
        port = Mock()
        port.write.side_effect = serial.SerialTimeoutException()
        with patch('elsa_segger_rtt.serial_port.serial.Serial', return_value=port):
            transport = SerialTransport(Mock(), Mock())
        with self.assertRaisesRegex(RuntimeError, 'byte count is unknown'):
            transport.hw_write(b'abc')
        port.write.assert_called_once_with(b'abc')

    def test_earlier_settings_gain_defaults_without_losing_saved_values(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary, 'config.json')
            path.write_text(json.dumps({'ser_baud': [9600], 'char_format': 'utf-8'}), encoding='utf-8')
            settings = load_settings(path)
            self.assertEqual(settings['ser_baud'], [9600])
            self.assertEqual(settings['char_format'], 'utf-8')
            self.assertEqual(settings['rtt_rx_channel'], 0)
            self.assertEqual(settings['rtt_tx_channel'], 0)
            self.assertEqual(settings['ser_data_bits'], 8)
            self.assertEqual(settings['ser_parity'], 'N')
            self.assertEqual(settings['ser_stop_bits'], 1)
            self.assertEqual(settings['ser_flow_control'], 'none')
            settings['rtt_tx_channel'] = None
            save_settings(path, settings)
            self.assertIsNone(load_settings(path)['rtt_tx_channel'])
