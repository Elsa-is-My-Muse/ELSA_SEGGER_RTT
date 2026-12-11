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
