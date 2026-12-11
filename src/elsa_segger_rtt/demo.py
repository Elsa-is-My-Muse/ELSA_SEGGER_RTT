"""A hardware-free transport for exploring the console and plotting tools."""

import math
from time import monotonic

from .transport import Transport


class DemoTransport(Transport):
    def __init__(self, err_cb, warn_cb, char_format='asc', **kwargs):
        super().__init__(err_cb, warn_cb, char_format, **kwargs)
        self._opened = False
        self._echo = bytearray()
        self._started = 0.0
        self._next_sample = 0.0

    def hw_open(self):
        self._reset_receive()
        self._echo.clear()
        self._opened = True
        self._started = self._next_sample = monotonic()
        self._echo.extend(b'\x1b[92mDemo source connected.\x1b[0m\n')

    def hw_close(self):
        self._opened = False
        self._echo.clear()

    def hw_is_open(self):
        return self._opened

    def hw_write(self, data):
        if not self._opened:
            raise RuntimeError('The demo source is closed.')
        chunk = data[:128]
        self._echo.extend(chunk)
        return len(chunk)

    def _read_bytes(self):
        if not self._opened:
            return b''
        now = monotonic()
        result = bytes(self._echo)
        self._echo.clear()
        if now >= self._next_sample:
            t = now - self._started
            values = (40 * math.sin(t * 2), 25 * math.cos(t * 3), 15 * math.sin(t * 5))
            if self.telemetry_format == 'csv':
                line = ','.join(f'{value:.3f}' for value in values)
            elif self.telemetry_format == 'groups':
                line = ' '.join(f'{value:.3f}' for value in values) + ','
            else:
                scaled = ','.join(str(round(value * 1000)) for value in values)
                line = f'\x1b[36mTAG=DLOG SN(0)M*3({scaled})\x1b[0m'
            result += (line + '\n').encode('ascii')
            self._next_sample = max(self._next_sample + 0.05, now + 0.001)
        return result
