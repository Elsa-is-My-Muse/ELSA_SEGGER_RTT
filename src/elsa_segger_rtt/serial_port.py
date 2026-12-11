"""Serial port enumeration and transport."""

import serial
from serial.tools import list_ports

from .transport import Transport


def port_names():
    return [port.device for port in sorted(list_ports.comports())]


class SerialTransport(Transport):
    def __init__(self, err_cb, warn_cb, tag_detect_timeout_s=6.0,
                 read_rtt_data_interval_s=0.002, char_format='asc'):
        super().__init__(err_cb, warn_cb, tag_detect_timeout_s, read_rtt_data_interval_s, char_format)
        self.ser = serial.Serial(timeout=0, write_timeout=1)
        self.bytes_data = b''
        self.idle_ticks = 0

    def hw_open(self, port, baud=115200, rx_buffer_size=10240):
        self.hw_para_init()
        self.bytes_data = b''
        self.idle_ticks = 0
        self.ser.port = port
        self.ser.baudrate = baud
        try:
            self.ser.set_buffer_size(rx_buffer_size)
            self.ser.open()
            self.ser.reset_input_buffer()
        except (OSError, ValueError):
            self.hw_close()
            raise

    def hw_close(self):
        if self.ser.is_open:
            self.ser.close()

    def hw_is_open(self):
        return self.ser.is_open

    def hw_write(self, data):
        self.ser.write(bytes(data))

    def hw_read(self):
        try:
            incoming = self.ser.read_all()
            if self.char_format == 'hex':
                self.hw_data_hex_handle(incoming)
            elif self.char_format == 'asc':
                self.hw_data_handle(incoming.decode('latin-1'))
            elif self.char_format == 'utf-8':
                if incoming:
                    self.bytes_data += incoming
                    self.idle_ticks = int(0.006 / self.thread_run_interval_s)
                elif self.idle_ticks:
                    self.idle_ticks -= 1
                if self.bytes_data and self.idle_ticks == 0:
                    text = self.bytes_data.decode('utf-8', errors='ignore')
                    self.hw_data_handle(text.replace(r'\n', '\n'))
                    self.bytes_data = b''
        except (OSError, ValueError) as error:
            self.err_cb(f'Serial: {error}')
