"""Lossless RX byte recording and an unfiltered, decoded text companion."""

from datetime import datetime
from time import monotonic

from .stream import TerminalStream


class CaptureWriter:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        stem = datetime.now().strftime('capture-%Y%m%d-%H%M%S-%f')
        self.raw_path = directory / f'{stem}.bin'
        self.text_path = directory / f'{stem}.txt'
        self._formatter = TerminalStream()
        self._raw = self.raw_path.open('xb')
        try:
            self._text = self.text_path.open('x', encoding='utf-8', newline='')
        except OSError:
            self._raw.close()
            self.raw_path.unlink(missing_ok=True)
            raise
        self._last_flush = monotonic()

    def write(self, raw, text, timestamps=False):
        self._raw.write(raw)
        self._text.write(''.join(part for part, _ in self._formatter.feed(text, timestamps=timestamps)))
        if monotonic() - self._last_flush >= 1:
            self.flush()

    def flush(self):
        self._raw.flush()
        self._text.flush()
        self._last_flush = monotonic()

    def close(self):
        try:
            self._text.write(''.join(part for part, _ in self._formatter.feed('', final=True)))
        finally:
            try:
                self._text.close()
            finally:
                self._raw.close()
