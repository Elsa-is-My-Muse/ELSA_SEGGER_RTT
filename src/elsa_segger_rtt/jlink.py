"""SEGGER RTT transport over a J-Link probe."""

from time import monotonic, sleep

import pylink

from .transport import READ_BYTES, Transport


RTT_MARKER = b'SEGGER RTT'
SCAN_CHUNK_BYTES = 16_384
DISCOVERY_TIMEOUT_S = 2.0
CONTROL_BLOCK_NOT_FOUND = pylink.enums.JLinkRTTErrors.RTT_ERROR_CONTROL_BLOCK_NOT_FOUND


class JLinkTransport(Transport):
    def __init__(self, err_cb, warn_cb, char_format='asc'):
        super().__init__(err_cb, warn_cb, char_format)
        self.jlink = None
        self.rx_channel = 0
        self.tx_channel = 0
        self._rtt_started = False

    def _find_rtt_address(self, start_address, range_size):
        tail = b''
        for offset in range(0, range_size, SCAN_CHUNK_BYTES):
            size = min(SCAN_CHUNK_BYTES, range_size - offset)
            words = self.jlink.memory_read32(start_address + offset, size // 4)
            block = tail + b''.join(word.to_bytes(4, 'little') for word in words)
            marker = block.find(RTT_MARKER)
            if marker >= 0:
                return start_address + offset - len(tail) + marker
            tail = block[-(len(RTT_MARKER) - 1):]
        return start_address

    def _discover_channels(self):
        deadline = monotonic() + DISCOVERY_TIMEOUT_S
        while True:
            try:
                up_count = self.jlink.rtt_get_num_up_buffers()
                if up_count:
                    return up_count, self.jlink.rtt_get_num_down_buffers()
            except pylink.errors.JLinkRTTException as error:
                if error.code != CONTROL_BLOCK_NOT_FOUND:
                    raise
            if monotonic() >= deadline:
                raise RuntimeError('RTT control block was not found. Check that the firmware initializes RTT and '
                                   'verify the RTT address in Settings.')
            sleep(0.02)

    def _check_channel(self, channel, count, up):
        direction = 'up (RX)' if up else 'down (TX)'
        if not 0 <= channel < count:
            available = f'Channel indices are 0 through {count - 1}.' if count else 'The target exposes no buffers.'
            raise ValueError(f'RTT {direction} channel {channel} is unavailable. {available}')
        if not self.jlink.rtt_get_buf_descriptor(channel, up=up).SizeOfBuffer:
            raise ValueError(f'RTT {direction} channel {channel} is not configured by the target firmware.')

    def hw_open(self, speed=4000, chip='Cortex-M4', reset_flag=False, start_address=None, range_size=0,
                rx_channel=0, tx_channel=0):
        self._reset_receive()
        try:
            if self.jlink is None:
                self.jlink = pylink.JLink()
            self.jlink.open()
            self.jlink.set_tif(pylink.enums.JLinkInterfaces.SWD)
            self.jlink.connect(chip, speed=speed)
            if reset_flag:
                self.jlink.reset(ms=10, halt=False)

            address = self._find_rtt_address(start_address, range_size) if start_address is not None else None
            self.jlink.rtt_start(address)
            self._rtt_started = True
            up_count, down_count = self._discover_channels()
            self._check_channel(rx_channel, up_count, up=True)
            if tx_channel is not None:
                self._check_channel(tx_channel, down_count, up=False)
            self.rx_channel = rx_channel
            self.tx_channel = tx_channel
        except (OSError, TypeError, ValueError, RuntimeError, pylink.errors.JLinkException) as error:
            self.hw_close()
            raise RuntimeError(f'J-Link connection failed. {error}') from error

    def hw_close(self):
        started = self._rtt_started
        self._rtt_started = False
        if self.jlink is not None and self.jlink.opened():
            try:
                if started:
                    self.jlink.rtt_stop()
            except pylink.errors.JLinkException:
                pass
            finally:
                self.jlink.close()

    def hw_is_open(self):
        return self._rtt_started

    def hw_write(self, data):
        if self.tx_channel is None:
            raise RuntimeError('Set an RTT TX channel in Settings to send data.')
        try:
            return self.jlink.rtt_write(self.tx_channel, data)
        except pylink.errors.JLinkException as error:
            raise RuntimeError(f'J-Link send failed. {error}') from error

    def _read_bytes(self):
        try:
            return bytes(self.jlink.rtt_read(self.rx_channel, READ_BYTES))
        except pylink.errors.JLinkException as error:
            raise RuntimeError(f'J-Link receive failed. {error}') from error
