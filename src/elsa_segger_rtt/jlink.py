"""SEGGER RTT transport over a J-Link probe."""

from time import monotonic, sleep

import pylink

from .transport import READ_BYTES, Transport


RTT_MARKER = b'SEGGER RTT'
SCAN_CHUNK_BYTES = 16_384
DISCOVERY_TIMEOUT_S = 2.0
CONTROL_BLOCK_NOT_FOUND = pylink.enums.JLinkRTTErrors.RTT_ERROR_CONTROL_BLOCK_NOT_FOUND


class JLinkTransport(Transport):
    def __init__(self, err_cb, warn_cb, char_format='asc', **kwargs):
        super().__init__(err_cb, warn_cb, char_format, **kwargs)
        self.jlink = None
        self.rx_channel = 0
        self.tx_channel = 0
        self._rtt_started = False
        self._cancelled = lambda: False
        self.up_count = 0
        self.down_count = 0
        self.tx_capacity = 0

    def _check_cancelled(self):
        if self._cancelled():
            raise RuntimeError('Connection cancelled.')

    def _find_rtt_address(self, start_address, range_size):
        if range_size == 0:
            return start_address
        tail = b''
        for offset in range(0, range_size, SCAN_CHUNK_BYTES):
            self._check_cancelled()
            size = min(SCAN_CHUNK_BYTES, range_size - offset)
            words = self.jlink.memory_read32(start_address + offset, size // 4)
            block = tail + b''.join(word.to_bytes(4, 'little') for word in words)
            marker = block.find(RTT_MARKER)
            if marker >= 0:
                return start_address + offset - len(tail) + marker
            tail = block[-(len(RTT_MARKER) - 1):]
        raise RuntimeError('The RTT marker was not found in the configured search range.')

    def _discover_channels(self):
        deadline = monotonic() + DISCOVERY_TIMEOUT_S
        while True:
            self._check_cancelled()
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
        size = self.jlink.rtt_get_buf_descriptor(channel, up=up).SizeOfBuffer
        if not size or (not up and size < 2):
            raise ValueError(f'RTT {direction} channel {channel} is not configured by the target firmware.')
        return size

    def hw_open(self, speed=4000, chip='Cortex-M4', reset_flag=False, start_address=None, range_size=0,
                rx_channel=0, tx_channel=0, probe_serial=None, interface='SWD', cancelled=None):
        self._reset_receive()
        self._cancelled = cancelled or (lambda: False)
        try:
            if self.jlink is None:
                self.jlink = pylink.JLink()
            self._check_cancelled()
            if probe_serial is None:
                self.jlink.open()
            else:
                self.jlink.open(serial_no=probe_serial)
            self.jlink.set_tif(getattr(pylink.enums.JLinkInterfaces, interface))
            self.jlink.connect(chip, speed=speed)
            self._check_cancelled()
            if reset_flag:
                self.jlink.reset(ms=10, halt=False)

            address = self._find_rtt_address(start_address, range_size) if start_address is not None else None
            self._check_cancelled()
            self.jlink.rtt_start(address)
            self._rtt_started = True
            self.up_count, self.down_count = self._discover_channels()
            self._check_channel(rx_channel, self.up_count, up=True)
            self.tx_capacity = 0
            if tx_channel is not None:
                self.tx_capacity = self._check_channel(tx_channel, self.down_count, up=False)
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
            # Leave room for the ring buffer's empty/full sentinel.
            if self.tx_capacity > 1:
                data = data[:self.tx_capacity - 1]
            return self.jlink.rtt_write(self.tx_channel, data)
        except pylink.errors.JLinkException as error:
            raise RuntimeError(f'J-Link send failed. {error}') from error

    def _read_bytes(self):
        try:
            return bytes(self.jlink.rtt_read(self.rx_channel, READ_BYTES))
        except pylink.errors.JLinkException as error:
            raise RuntimeError(f'J-Link receive failed. {error}') from error

    def channel_info(self):
        channels = []
        for up, count in ((True, self.up_count), (False, self.down_count)):
            for index in range(min(count, 128)):
                self._check_cancelled()
                try:
                    desc = self.jlink.rtt_get_buf_descriptor(index, up=up)
                    if desc.SizeOfBuffer:
                        name = bytes(desc.acName).decode('utf-8', errors='replace')
                        channels.append(('RX' if up else 'TX', index, name, int(desc.SizeOfBuffer)))
                except pylink.errors.JLinkException:
                    continue
        return tuple(channels)


def probe_serial_numbers():
    probe = pylink.JLink()
    try:
        return sorted({str(info.SerialNumber) for info in probe.connected_emulators()})
    finally:
        if probe.opened():
            probe.close()
