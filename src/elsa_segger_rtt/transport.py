"""Shared receive decoding, buffering, and waveform packet dispatch."""

import codecs
import math
import re
from queue import Empty, Queue

from .stream import LineBuffer, STYLE_TAG


READ_BYTES = 8_192
RECEIVE_QUEUE_CHUNKS = 64
DLOG_SAMPLE = re.compile(
    r'\bM\*([0-9]{1,2})\(\s*([+-]?[0-9]{1,20})\s*,\s*'
    r'([+-]?[0-9]{1,20})\s*,\s*([+-]?[0-9]{1,20})\s*\)'
)


class Transport:
    def __init__(self, err_cb, warn_cb, char_format='asc', telemetry_format='dlog', escaped_newlines=True):
        if char_format not in ('asc', 'utf-8', 'hex'):
            raise ValueError('Select ASCII, UTF-8, or Hex as the receive format.')
        self.err_cb = err_cb
        self.warn_cb = warn_cb
        self.char_format = char_format
        self.telemetry_format = telemetry_format
        self.escaped_newlines = escaped_newlines
        self._waveform_callbacks = []
        self._reset_receive()

    def _reset_receive(self):
        self._receive_queue = Queue(maxsize=RECEIVE_QUEUE_CHUNKS)
        self._telemetry = LineBuffer()
        self._utf8_decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self._trailing_backslash = ''
        self._trailing_cr = ''
        self._read_failed = False

    def hw_read(self):
        if self._read_failed or self._receive_queue.full():
            return b''
        try:
            data = self._read_bytes()
        except (OSError, ValueError, RuntimeError) as error:
            self._read_failed = True
            self.err_cb(str(error))
            return b''
        if data:
            text = self._decode(data)
            if text:
                self._receive_queue.put_nowait(text)
                self._dispatch_telemetry(text)
        return data

    def _decode(self, data, final=False):
        if self.char_format == 'hex':
            return ''.join(' ' + data[offset:offset + 32].hex(' ') + '\n'
                           for offset in range(0, len(data), 32))
        if self.char_format == 'asc':
            text = data.decode('latin-1')
        else:
            text = self._trailing_backslash + self._utf8_decoder.decode(data, final=final)
            if self.escaped_newlines:
                if not final and text.endswith('\\'):
                    self._trailing_backslash = '\\'
                    text = text[:-1]
                else:
                    self._trailing_backslash = ''
                text = text.replace(r'\n', '\n')
        text = self._trailing_cr + text
        self._trailing_cr = ''
        if not final and text.endswith('\r'):
            self._trailing_cr = '\r'
            text = text[:-1]
        return text.replace('\r\n', '\n').replace('\r', '\n')

    def _dispatch_telemetry(self, text):
        if self.char_format == 'hex' or self.telemetry_format == 'off' or not self._waveform_callbacks:
            return
        if self.telemetry_format == 'groups':
            # A comma ends each group of whitespace-separated numeric values.
            text = text.replace('\n', ' ').replace(',', '\n')
        for line in self._telemetry.feed(text):
            if not line:
                continue
            if self.telemetry_format in ('csv', 'groups'):
                visible = STYLE_TAG.sub('', line).strip()
                fields = visible.split(',') if self.telemetry_format == 'csv' else visible.split()
                if not 1 <= len(fields) <= 8:
                    continue
                try:
                    samples = [float(field) for field in fields]
                except ValueError:
                    continue
                if not all(math.isfinite(value) and abs(value) <= 1e100 for value in samples):
                    continue
            else:
                _, marker, fields = line.partition('TAG=DLOG')
                packet = DLOG_SAMPLE.search(fields) if marker else None
                if packet is None:
                    continue
                scale = int(packet.group(1))
                samples = [int(part) / 10**scale for part in packet.groups()[1:]]
            for callback in self._waveform_callbacks:
                try:
                    callback(samples)
                except Exception as error:
                    self.warn_cb(f'Waveform packet error: {error}')

    def reg_dlog_M_callback(self, callback):
        self._waveform_callbacks.append(callback)

    def read_output(self, final=False):
        chunks = []
        for _ in range(RECEIVE_QUEUE_CHUNKS):
            try:
                chunks.append(self._receive_queue.get_nowait())
            except Empty:
                break
        if final:
            tail = self._decode(b'', final=True)
            chunks.append(tail)
            self._dispatch_telemetry(tail)
        return ''.join(chunks)
