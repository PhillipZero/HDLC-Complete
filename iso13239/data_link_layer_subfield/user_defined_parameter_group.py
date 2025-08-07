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
from .parameter_field import ParameterField


class UserDefinedParametersGroup(object):

    # 5.5.3.2.2 Figure 12 - Group identifier encoding for data link layer
    # subfields
    GROUP_IDENTIFIER = 0xf0

    # 5.5.3.2.2.2 Table 10
    # and
    # 7.2.2 Table 14
    PARAMETER_SET_ID = 0

    def __init__(self, parameter_set_identification=b""):
        self.parameter_set_identification = parameter_set_identification
        return

    def __str__(self):
        res = ""

        if self.parameter_set_identification:
            res = f"UserDefinedParameters({self.parameter_set_identification})"

        return res

    def to_bytes(self):
        if not self.parameter_set_identification:
            return b""

        pi_bytes = self.PARAMETER_SET_ID.to_bytes(1, byteorder='big')

        pl = len(self.parameter_set_identification)
        if pl > 255:
            raise Exception('Parameter set identifier too long')
        pl_bytes = pl.to_bytes(1, byteorder='big')

        return pi_bytes + pl_bytes + self.parameter_set_identification

    def from_bytes(self, data):
        pi = data[0]
        if pi != self.PARAMETER_SET_ID:
            return 0

        pl = data[1]

        self.parameter_set_identification = data[2:2+pl]
        return 2 + pl

    pass
