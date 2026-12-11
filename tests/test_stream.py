"""Regression tests for the terminal stream."""

import unittest

from elsa_segger_rtt.stream import TerminalStream
from elsa_segger_rtt.transport import RECEIVE_QUEUE_CHUNKS, Transport


class TerminalStreamTests(unittest.TestCase):
    def test_unterminated_prompt_is_displayed(self):
        stream = TerminalStream()
        self.assertEqual(list(stream.feed('ready> ')), [('ready> ', None)])

    def test_color_marker_can_span_chunks(self):
        text = 'BDSCOL(16711680)ready\nplain\n'
        for split in range(1, len(text)):
            with self.subTest(split=split):
                stream = TerminalStream()
                segments = list(stream.feed(text[:split])) + list(stream.feed(text[split:]))
                self.assertEqual(''.join(part for part, _ in segments), 'ready\nplain\n')
                self.assertEqual(''.join(part for part, color in segments if color == '#FF0000'), 'ready\n')

    def test_filter_uses_complete_lines_and_recovers_after_limit(self):
        stream = TerminalStream(line_limit=12)
        terms = ('TRACE',)
        self.assertEqual(list(stream.feed('TR', terms)), [])
        self.assertEqual(list(stream.feed('ACE\nready\n', terms)), [('ready\n', None)])
        warning, = list(stream.feed('x' * 13, terms))
        self.assertIn('over 12 characters', warning[0])
        self.assertEqual(list(stream.feed('spill\nTRACE\n', terms, keep_matches=True)), [('TRACE\n', None)])

    def test_filter_toggle_during_partial_line(self):
        stream = TerminalStream()
        self.assertEqual(list(stream.feed('rea')), [('rea', None)])
        self.assertEqual(list(stream.feed('dy\nskip\nsho', ('skip',))), [('dy\n', None)])
        self.assertEqual(list(stream.feed('w> ')), [('show> ', None)])

    def test_timestamp_does_not_repeat_mid_line(self):
        stream = TerminalStream()
        first, = list(stream.feed('ready', timestamps=True))
        self.assertRegex(first[0], r'^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\] ready$')
        self.assertEqual(list(stream.feed('>\n', timestamps=True)), [('>\n', None)])

    def test_disconnect_flushes_non_marker_suffix(self):
        stream = TerminalStream()
        self.assertEqual(list(stream.feed('board BDS')), [('board ', None)])
        self.assertEqual(list(stream.feed('', final=True)), [('BDS', None)])

    def test_ansi_foreground_sequences_survive_split_reads(self):
        text = '\x1b[31mred\n\x1b[38;5;46mgreen\x1b[38;2;1;2;3mcustom\x1b[0mplain'
        expected = [('red\n', '#EF7070'), ('green', '#00FF00'), ('custom', '#010203'), ('plain', None)]
        for split in range(len(text) + 1):
            with self.subTest(split=split):
                stream = TerminalStream()
                segments = list(stream.feed(text[:split])) + list(stream.feed(text[split:], final=True))
                from itertools import groupby
                merged = [(''.join(part for part, _ in group), color)
                          for color, group in groupby(segments, key=lambda segment: segment[1])]
                self.assertEqual(merged, expected)

    def test_filter_flushes_a_matching_unterminated_line(self):
        stream = TerminalStream()
        self.assertEqual(list(stream.feed('ready', ('ready',), keep_matches=True)), [])
        self.assertEqual(list(stream.feed('> ', ('ready',), keep_matches=True, final=True)), [('ready> ', None)])


class ChunkTransport(Transport):
    def __init__(self, chunks, mode='asc'):
        self.chunks = iter(chunks)
        self.errors = []
        super().__init__(self.errors.append, self.errors.append, mode)

    def _read_bytes(self):
        chunk = next(self.chunks, b'')
        if isinstance(chunk, Exception):
            raise chunk
        return chunk


class ReceiveTests(unittest.TestCase):
    def test_utf8_and_escaped_newline_can_span_reads(self):
        transport = ChunkTransport([b'caf\xc3', b'\xa9\\', b'n', b'\xff', b'\xe2'], 'utf-8')
        for expected in ('caf', '\u00e9', '\n', '\ufffd', ''):
            transport.hw_read()
            self.assertEqual(transport.read_output(), expected)
        self.assertEqual(transport.read_output(final=True), '\ufffd')

    def test_waveform_packet_matches_reference_format(self):
        transport = ChunkTransport([b'BDSCOL(16711680)TAG=DL', b'OG SN(0)M*2(125,-50,300)\r', b'\n'])
        samples = []
        transport.reg_dlog_M_callback(samples.append)
        transport.hw_read()
        transport.hw_read()
        self.assertEqual(samples, [])
        transport.hw_read()
        self.assertEqual(samples, [[1.25, -0.50, 3.00]])
        self.assertIn('TAG=DLOG', transport.read_output())

    def test_receive_queue_pauses_when_full(self):
        transport = ChunkTransport([b'a'] * RECEIVE_QUEUE_CHUNKS + [b'b'])
        for _ in range(RECEIVE_QUEUE_CHUNKS + 2):
            transport.hw_read()
        self.assertEqual(transport.read_output(), 'a' * RECEIVE_QUEUE_CHUNKS)
        transport.hw_read()
        self.assertEqual(transport.read_output(), 'b')

    def test_receive_error_is_reported_once_and_pending_output_remains(self):
        transport = ChunkTransport([b'last line\n', OSError('Connection interrupted.'), b'ignored'])
        for _ in range(4):
            transport.hw_read()
        self.assertEqual(transport.errors, ['Connection interrupted.'])
        self.assertEqual(transport.read_output(final=True), 'last line\n')

    def test_numeric_csv_telemetry_rejects_invalid_rows(self):
        transport = ChunkTransport([b'1,-2.5,3e', b'2\r', b'\nNaN,1\n1,inf\n',
                                    b'1,2,3,4,5,6,7,8,9\n\x1b[32m4,5\x1b[0m\n'])
        transport.telemetry_format = 'csv'
        samples = []
        transport.reg_dlog_M_callback(samples.append)
        for _ in range(4):
            transport.hw_read()
        self.assertEqual(samples, [[1.0, -2.5, 300.0], [4.0, 5.0]])

    def test_numeric_groups_accept_rttview_style_streams(self):
        transport = ChunkTransport([b'11 22, 33', b' 44,\r\n55 66', b',invalid,77 88,'])
        transport.telemetry_format = 'groups'
        samples = []
        transport.reg_dlog_M_callback(samples.append)
        for _ in range(3):
            transport.hw_read()
        self.assertEqual(samples, [[11.0, 22.0], [33.0, 44.0], [55.0, 66.0], [77.0, 88.0]])
