"""Serial port enumeration and transport."""

import serial
from serial.tools import list_ports

from .transport import READ_BYTES, Transport


SERIAL_DATA_BITS = {'5': serial.FIVEBITS, '6': serial.SIXBITS,
                    '7': serial.SEVENBITS, '8': serial.EIGHTBITS}
SERIAL_PARITIES = {'None': serial.PARITY_NONE, 'Even': serial.PARITY_EVEN, 'Odd': serial.PARITY_ODD,
                   'Mark': serial.PARITY_MARK, 'Space': serial.PARITY_SPACE}
SERIAL_STOP_BITS = {'1': serial.STOPBITS_ONE, '1.5': serial.STOPBITS_ONE_POINT_FIVE, '2': serial.STOPBITS_TWO}
SERIAL_FLOW_CONTROL = {'None': 'none', 'RTS/CTS': 'rtscts', 'XON/XOFF': 'xonxoff', 'DSR/DTR': 'dsrdtr'}


def port_names():
    return [port.device for port in sorted(list_ports.comports())]


class SerialTransport(Transport):
    def __init__(self, err_cb, warn_cb, char_format='asc', **kwargs):
        super().__init__(err_cb, warn_cb, char_format, **kwargs)
        self.ser = serial.Serial(timeout=0, write_timeout=1)
        self._write_limit = 4096

    def hw_open(self, port, baud=115200, data_bits=8, parity='N', stop_bits=1, flow_control='none',
                dtr=True, rts=True):
        if flow_control not in SERIAL_FLOW_CONTROL.values():
            raise ValueError('Select a supported serial flow control mode.')
        self._reset_receive()
        try:
            self.ser.port = port
            self.ser.baudrate = baud
            self._write_limit = max(1, baud // 30)
            self.ser.bytesize = data_bits
            self.ser.parity = parity
            self.ser.stopbits = stop_bits
            self.ser.xonxoff = flow_control == 'xonxoff'
            self.ser.rtscts = flow_control == 'rtscts'
            self.ser.dsrdtr = flow_control == 'dsrdtr'
            self.ser.dtr = dtr
            self.ser.rts = rts
            self.ser.open()
            if hasattr(self.ser, 'set_buffer_size'):
                self.ser.set_buffer_size(10_240)
            self.ser.reset_input_buffer()
        except (OSError, ValueError) as error:
            self.hw_close()
            raise RuntimeError(f'Serial connection failed. {error}') from error

    def hw_close(self):
        if self.ser.is_open:
            self.ser.close()

    def hw_is_open(self):
        return self.ser.is_open

    def hw_write(self, data):
        try:
            # Keep each blocking write short, including at low baud rates.
            return self.ser.write(data[:self._write_limit])
        except serial.SerialTimeoutException as error:
            raise RuntimeError('Serial send timed out. The transmitted byte count is unknown.') from error
        except OSError as error:
            raise RuntimeError(f'Serial send failed. {error}') from error

    def _read_bytes(self):
        try:
            return self.ser.read(min(self.ser.in_waiting, READ_BYTES))
        except OSError as error:
            raise RuntimeError(f'Serial receive failed. {error}') from error
