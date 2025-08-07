# -*- coding: utf-8 -*-
"""
Copyright (c) 2025 Ralph A Preston

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the “Software”), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
IN THE SOFTWARE.

Except as contained in this notice, the name of Ralph A Preston shall not
be used in advertising or otherwise to promote the sale, use or other dealings
in this Software without prior written authorization from Ralph A Preston.
"""
import serial
import sys


class SerialInterface(object):
    """
    Interface to serial port or virtual serial port
    """
    NEWLINE_BYTES = [10, 13]  # /n, /r

    def __init__(self, do_stop, serial_interface, port, logger=None,
                 interface_id="COM", virtual=""):
        self.do_stop = do_stop
        self._serial_interface = serial_interface
        self.port = port
        self.logger = logger
        self.interface_id = interface_id
        self.virtual = virtual

        self.error = False

        # count of bytes read and written
        self.byte_count_rx = 0
        self.byte_count_tx = 0
        return

    def open(self):
        self.error = False
        if not self.port.is_open:
            self.port.open()
        if not self.port.is_open:
            self._my_log_error(f"Port cannot be opened")
            self.error = True
            return False

        self.port.reset_input_buffer()
        res = self.port.reset_output_buffer()
        if res and res not in [None, True]:
            self._my_log_error(f"reset_output_buffer: {res}")
        return True

    def close(self):
        if self.port:
            self.port.close()

    def flush(self):
        return self.port.flush()

    def read(self):
        try:
            byte = self.port.read(1)
        except serial.SerialException as ex:
            # this can happen if the underlying serial port has a bad file
            # descriptor
            self._my_log_error(f"{ex}")
            return None
        if len(byte) < 1:
            return None
        self.byte_count_rx += 1
        byte = byte[0]
        if self.logger:
            byte_int_str = f"({byte})"
            byte_str = chr(byte)
            if byte in SerialInterface.NEWLINE_BYTES:
                byte_str = ""
            self.logger.debug(f"SerialInterface {self.interface_id:<3}: "
                f"{self.byte_count_rx+self.byte_count_tx}={self.byte_count_tx}"
                f"+{self.byte_count_rx:<4} {'<- ':>3}  0x{byte:<4x} "
                f"{byte_int_str:<5} {'':<1}'{byte_str}'")
        return byte

    def write(self, byte):
        self.byte_count_tx += 1
        if self.logger:
            byte_int_str = f"({byte})"
            byte_str = chr(byte)
            if byte in SerialInterface.NEWLINE_BYTES:
                byte_str = ""
            self.logger.debug(f"SerialInterface {self.interface_id:<3}: "
                f"{self.byte_count_rx+self.byte_count_tx}={self.byte_count_tx}"
                f"+{self.byte_count_rx:<4} {' ->':>3}  0x{byte:<4x} "
                f"{byte_int_str:<5} {'':<1}'{byte_str}'")
        # res = 0
        # while not res and not self.do_stop.is_set():
        res = self.port.write(int.to_bytes(byte, 1, "big"))

        return res

    def _my_log_error(self, msg):
        if self.logger:
            self.logger.error(f"SerialInterface {self.interface_id}: {msg}")
        else:
            print(f"{self.interface_id} {msg}", file=sys.stderr)
        return

    pass  # End of class SerialInterface
