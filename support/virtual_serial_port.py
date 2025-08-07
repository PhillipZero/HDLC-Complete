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
import sys
import time


class VirtualSerialPort(object):

    BUFFER_SIZE = 4
    TYPE = "virtual"

    line = [queue.Queue(), queue.Queue()]
    line_used = [False, False]

    def __init__(self, interface):
        if False not in VirtualSerialPort.line_used:
            raise ValueError(f"{interface} too many instances")

        self.interface = interface
        self.line_index = VirtualSerialPort.line_used.index(False)
        VirtualSerialPort.line[self.line_index] = queue.Queue(
            maxsize=VirtualSerialPort.BUFFER_SIZE)
        VirtualSerialPort.line_used[self.line_index] = True
        print(f"opened VirtualSerialPort {self.interface}, index={self.line_index+1}")

        self.is_open = False
        self._byte_counts = [0, 0]
        self._replacement_index = 0
        self._replacement_byte_indexes = [[], []]
        self._replacement_byte_values = [[], []]
        return

    def close(self):
        VirtualSerialPort.line_used[self.line_index] = False
        self.is_open = False
        self._byte_counts = [0, 0]
        self._replacement_index = 0
        self._replacement_byte_indexes = [[], []]
        self._replacement_byte_values = [[], []]
        return

    def flush(self):
        oldq = VirtualSerialPort.line[self.line_index]
        while not oldq.empty():
            time.sleep(0.01)
        return True

    def open(self):
        VirtualSerialPort.line[self.line_index] = queue.Queue(
            maxsize=VirtualSerialPort.BUFFER_SIZE)
        VirtualSerialPort.line_used[self.line_index] = True
        self._byte_counts = [0, 0]
        self._replacement_index = 0
        self.is_open = True
        return True

    def replace_bytes(self, byte_numbers, replacements):
        assert len(byte_numbers) == len(replacements), ("Lists must be the "
                                                        "same length")
        self._replacement_byte_indexes[self.line_index] = copy.copy(byte_numbers)
        self._replacement_byte_values[self.line_index] = copy.copy(replacements)
        return

    @staticmethod
    def reset_input_buffer():
        return True

    def reset_output_buffer(self):
        """
        Warning: when using real rs232 serial ports, this also caused the input
        buffer to be reset

        :return:
        """
        oldq = VirtualSerialPort.line[self.line_index]
        VirtualSerialPort.line[self.line_index] = queue.Queue(
            maxsize=VirtualSerialPort.BUFFER_SIZE)
        drop_list = []
        while True:
            try:
                byte = oldq.get_nowait()
                drop_list.append(byte)
                print(f"VirtualSerialPort {self.line_index+1}: "
                      f"reset_output_buffer dropping: "
                      f"0x{byte:x} ({byte}) '{chr(byte)}'",
                      file=sys.stderr)
            except queue.Empty:
                break
        return drop_list

    def read(self, count):
        ridx = (self.line_index + 1) % 2
        val = []
        for _ in range(count):
            try:
                iival = VirtualSerialPort.line[ridx].get_nowait()
                # print(f"{self.interface}: {ridx} read {iival}")
                val.append(iival)
            except queue.Empty:
                break
        return val

    def write(self, value):
        lidx = self.line_index
        v1 = v2 = 0
        if self._replacement_byte_indexes[lidx]:
            if (self._byte_counts[lidx] == self._replacement_byte_indexes[lidx][
                    self._replacement_index]):
                new_value = self._replacement_byte_values[lidx][
                    self._replacement_index]
                v1 = int.from_bytes(value, "big")
                v2 = int.from_bytes(new_value, "big")
                value = new_value
        try:
            VirtualSerialPort.line[lidx].put_nowait(int.from_bytes(value, "big"))
        except queue.Full:
            return 0
        if self._replacement_byte_indexes[lidx]:
            if (self._byte_counts[lidx] == self._replacement_byte_indexes[lidx][
                        self._replacement_index]):
                print(f"VirtualSerialPort {lidx+1}: replacing byte number "
                      f"{self._replacement_byte_indexes[lidx][self._replacement_index]}, "
                      f"0x{v1:0x} with 0x{v2:0x}, may cause FCS failure",
                      file=sys.stderr)
                self._replacement_index += 1
                # when done, make the upper if test fail,
                # if self._replacement_byte_indexes[lidx]: <- False
                if self._replacement_index >= len(self._replacement_byte_indexes[lidx]):
                    self._replacement_byte_indexes[lidx] = []
        self._byte_counts[lidx] += 1
        # print(f"{self.interface}: {lidx} wrote {value}")
        return 1

    pass
