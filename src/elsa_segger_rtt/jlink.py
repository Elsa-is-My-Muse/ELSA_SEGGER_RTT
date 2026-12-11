import pylink
from .transport import Transport


def convert_numbers_to_string(numbers, byte_size=4):
    # The probe returns native words. Preserve little-endian byte order.
    byte_seq = (number.to_bytes(byte_size, 'little', signed=False) for number in numbers)
    return ''.join(map(lambda b: ''.join(chr(x) for x in b), byte_seq))


class JLinkTransport(Transport):
    def __init__(self, err_cb, warn_cb, chip='Cortex-M4', speed=4000,
                 read_size=8192, tag_detect_timeout_s=6.0, read_rtt_data_interval_s=0.002, char_format='asc', **kwargs):
        super().__init__(err_cb, warn_cb, tag_detect_timeout_s, read_rtt_data_interval_s, char_format, **kwargs)
        self.jlink = None
        self.speed = speed
        self.chip = chip
        self.rx_timeout = read_rtt_data_interval_s
        self.terminal = 0
        self.buffer_idx = 0
        self.read_size = read_size
        self.rtt_is_start = False
        self.clk = 0
        self.bytes_data = b''

    def find_rtt_address(self, start_address, range_size):
        if start_address is not None:
            num_bytes = self.jlink.memory_read32(start_address,  (range_size // 4))
            mem_data = convert_numbers_to_string(num_bytes)
            return mem_data.find("SEGGER RTT")
        else:
            return -1

    def hw_open(self, speed=4000, chip='Cortex-M4', reset_flag=True, start_address=None, range_size=0):
        try:
            self.hw_para_init()
            self.bytes_data = b''
            self.clk = 0
            self.speed = speed
            self.chip = chip
            if self.jlink is None:
                self.jlink = pylink.JLink()
            self.jlink.open()
            self.jlink.set_tif(pylink.enums.JLinkInterfaces.SWD)
            self.jlink.set_speed(self.speed)
            self.jlink.connect(self.chip)
            if reset_flag:
                self.jlink.reset(ms=10, halt=False)

            offset = self.find_rtt_address(start_address, range_size)
            if offset >= 0:
                start_address += offset

            if self.jlink.connected():
                self.jlink.swo_flush()
                self.jlink.rtt_start(start_address)
                self.rtt_is_start = True
        except (OSError, TypeError, ValueError, pylink.errors.JLinkException) as error:
            self.hw_close()
            raise RuntimeError(f'J-Link connection failed: {error}') from error

    def hw_close(self):
        self.rtt_is_start = False
        if self.jlink is not None and self.jlink.opened():
            try:
                self.jlink.rtt_stop()
            except pylink.errors.JLinkException:
                pass
            self.jlink.close()

    def hw_is_open(self):
        return self.rtt_is_start

    def hw_write(self, data):
        try:
            self.jlink.rtt_write(0, data)
        except pylink.errors.JLinkException as error:
            raise RuntimeError(f'J-Link write failed: {error}') from error

    def hw_read(self):
        try:
            if self.rtt_is_start:
                rtt_data = self.jlink.rtt_read(self.buffer_idx, self.read_size)
                if self.char_format == 'asc':
                    rtt_data_str = ''.join([chr(v) for v in rtt_data])
                    self.hw_data_handle(rtt_data_str)
                elif self.char_format == 'hex':
                    self.hw_data_hex_handle(bytes(rtt_data))
                elif self.char_format == 'utf-8':
                    # utf-8
                    if len(rtt_data) > 0:
                        self.bytes_data += bytes(rtt_data)
                        self.clk = int((6 / (self.rx_timeout * 1000)))
                    else:
                        if self.clk != 0:
                            self.clk -= 1
                    if self.clk == 0:
                        decoded_str = self.bytes_data.decode('utf-8', errors='ignore')
                        decoded_str = decoded_str.replace("\\n", "\n")
                        self.hw_data_handle(decoded_str)
                        self.bytes_data = b''
                else:
                    self.err_cb(f"J-Link: unsupported data format {self.char_format}.\n")
        except Exception as e:
            self.err_cb('J-Link: %s\n' % e)
