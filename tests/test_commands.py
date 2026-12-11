"""Regression coverage for command parsing and saved-setting migration."""

import unittest

from elsa_segger_rtt.commands import MAX_SEND_BYTES, parse_rtt_range, parse_tx
from elsa_segger_rtt.settings import default_settings, normalize_settings


class CommandTests(unittest.TestCase):
    def test_text_whitespace_and_annotation_options(self):
        self.assertEqual(parse_tx('  cmd (comment) ', 'Text', '\r\n'), b'cmd\r\n')
        self.assertEqual(parse_tx('  cmd (1) ', 'Text', '', False), b'  cmd (1) ')
        self.assertEqual(parse_tx('caf\u00e9', 'Text', '\n'), b'caf\xc3\xa9\n')

    def test_hex_is_exact_and_does_not_append_endings(self):
        self.assertEqual(parse_tx('01 0a FF', 'Hex', '\r\n'), b'\x01\x0a\xff')
        self.assertEqual(parse_tx('000102ff', 'Hex', '\n'), b'\x00\x01\x02\xff')
        for invalid in ('01 GG', '12345', '0x12', '111 22'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_tx(invalid, 'Hex', '')

    def test_send_limit(self):
        with self.assertRaisesRegex(ValueError, '1 MiB'):
            parse_tx('x' * (MAX_SEND_BYTES + 1), 'Text', '')

    def test_rtt_address_modes(self):
        self.assertEqual(parse_rtt_range(''), (None, 0))
        self.assertEqual(parse_rtt_range('0x20000000'), (0x20000000, 0))
        self.assertEqual(parse_rtt_range('0x20000000 0x1000'), (0x20000000, 0x1000))
        for invalid in ('0x20000001', '0x20000000 0x3', '0x20000000 0x0', '0xfffffff0 0x20'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_rtt_range(invalid)


class MigrationTests(unittest.TestCase):
    def test_legacy_history_becomes_typed_history(self):
        result = normalize_settings({'user_input_data': ['aa ff'], 'tx_mode': 'Hex', 'line_break': '\r\n'})
        self.assertEqual(result['command_history'], [dict(text='aa ff', mode='Hex', ending='\r\n',
                                                         strip_annotations=True)])
        self.assertEqual(normalize_settings(result), result)

    def test_invalid_fields_recover_individually(self):
        result = normalize_settings({'jk_speed': -1, 'jk_probe_serial': 'invalid', 'ser_stop_bits': 1.5,
                                     'rtt_tx_channel': None, 'ser_baud': [0, '9600'], 'font_size': 0,
                                     'y_range': [float('nan'), 1], 'curves_name': 'X&&X',
                                     'command_presets': [None, {'name': 'bad', 'text': 'a', 'mode': 'wrong'}]})
        defaults = default_settings()
        for field in ('jk_speed', 'jk_probe_serial', 'ser_baud', 'font_size', 'y_range', 'curves_name', 'command_presets'):
            self.assertEqual(result[field], defaults[field])
        self.assertIsNone(result['rtt_tx_channel'])
        self.assertEqual(result['ser_stop_bits'], 1.5)

    def test_named_presets_preserve_send_format(self):
        preset = dict(name='Sample', text='00ff', mode='Hex', ending='', strip_annotations=False)
        result = normalize_settings({'command_presets': [preset, preset]})
        self.assertEqual(result['command_presets'], [preset])
