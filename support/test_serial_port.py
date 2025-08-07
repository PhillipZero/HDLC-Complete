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
import copy
import queue
import serial
import sys
import time


class TestSerialPort(serial.Serial):

    TYPE = "rs232"

    def __init__(self, *args, **kwargs):
        super(TestSerialPort, self).__init__(*args, **kwargs)
        self._byte_counts = 0
        self._replacement_index = 0
        self._replacement_byte_indexes = []
        self._replacement_byte_values = []

    def open(self):
        super(TestSerialPort, self).open()
        self._byte_counts = 0
        self._replacement_index = 0
        return True

    def replace_bytes(self, byte_numbers, replacements):
        assert len(byte_numbers) == len(replacements), ("Lists must be the "
                                                        "same length")
        self._replacement_byte_indexes = copy.copy(byte_numbers)
        self._replacement_byte_values = copy.copy(replacements)
        return

    def write(self, value):
        new_value = value
        if self._replacement_byte_indexes:
            if (self._byte_counts == self._replacement_byte_indexes[
                    self._replacement_index]):
                new_value = self._replacement_byte_values[
                    self._replacement_index]
                # v1 = int.from_bytes(value, "big")
                # v2 = int.from_bytes(new_value, "big")
                #
                # print(f"TestSerialPort: replacing byte number "
                #       f"{self._replacement_byte_indexes[self._replacement_index]}, "
                #       f"0x{v1:0x} with 0x{v2:0x}, may cause FCS failure",
                #       file=sys.stderr)
                self._replacement_index += 1
                # when done, make the upper if test fail,
                # if self._replacement_byte_indexes: <- False
                if self._replacement_index >= len(self._replacement_byte_indexes):
                    self._replacement_byte_indexes = []

        self._byte_counts += 1

        return super(TestSerialPort, self).write(new_value)

    pass
