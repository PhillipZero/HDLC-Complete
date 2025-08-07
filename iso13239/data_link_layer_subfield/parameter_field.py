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


class ParameterField(object):
    """
    5.5.3.2.2.2 Parameter field elements
    """
    PL = 1  # 5.5.3.1.2 Figure 9, always 1 byte

    def __init__(self, identifier=None, value=None, value_length=0):
        """

        :param identifier: the parameter identifier value
        :param value: and integer or bytearray, if a bytearray the
        value_length must be supplied
        :param value_length: optional for integers, required for bytearray
        values
        """
        self.identifier = identifier
        self.value = value
        # for generating bytes, the value_length is determined based upon the
        # value, it will be from 1 to 4 bytes, depending upon the value
        self.value_length = value_length
        return

    def __str__(self):
        res = ""

        if self.value:
            res = f"{self.identifier}={self.value}"

        return res

    def to_bytes(self):
        """
        PI: parameter identifier is always 1 byte
        PL: parameter length is always 2 byte

        :return:
        """
        res = self.identifier.to_bytes(1, "big")

        if self.value is None:
            val_len_bytes = b"\x00"
            val_bytes = b""
        else:
            if self.value_length:
                val_len = self.value_length
            else:
                val_len = 0
                if self.value < 255:
                    val_len = 1
                elif self.value < 65535:
                    val_len = 2
                elif self.value < 16777215:
                    val_len = 3
                elif self.value < 4294967295:
                    val_len = 4

            val_len_bytes = val_len.to_bytes(self.PL, "big")
            val_bytes = self.value.to_bytes(val_len, "big")

        res = res + val_len_bytes + val_bytes

        return res

    def from_bytes(self, data):
        ident = data[0]
        self.identifier = ident

        val_len = data[1]
        self.value_length = val_len

        if val_len == 1:
            # do this because int.from_bytes() doesn't work 1 byte values
            val = data[2]
        else:
            val = int.from_bytes(data[2:2+val_len], "big")
        self.value = val
        return 2+val_len

    pass
