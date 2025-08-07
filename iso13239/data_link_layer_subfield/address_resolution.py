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


class AddressResolution(object):
    """
    7.2.2 Parameter field elements
    """

    # 7.2.2 Figure 21 - General purpose XID data link layer
    GROUP_IDENTIFIER = 0x41
    GROUP_LENGTH = 2  # two octets

    # 7.2.2 Table 14
    UNIQUE_IDENTIFIER = 1
    LOCAL_DATA_LINK_LAYER_ADDRESS = 2

    def __init__(self, unique_identifier=None, address=0):
        self.unique_identifier = unique_identifier
        self.address = address
        return

    def __str__(self):
        res = ""

        res_strs = []
        if self.unique_identifier:
            res_strs.append(f"unique_identifier={self.unique_identifier}")

        if self.address:
            res_strs.append(f"address={self.address}")

        if res_strs:
            res = f"AddressResolution({', '.join(res_strs)})"

        return res

    def to_bytes(self):
        elements = [
            (self.UNIQUE_IDENTIFIER, self.unique_identifier),
            (self.LOCAL_DATA_LINK_LAYER_ADDRESS, self.address),
        ]

        res = b""

        for pi, val in elements:
            if val:
                _tmp = ParameterField(pi, val)
                res += _tmp.to_bytes()

        if not res:
            return res

        return res

    def from_bytes(self, data):
        pf = ParameterField()

        index = 0
        while index < len(data):
            res = pf.from_bytes(data[index:])
            index += res
            if pf.identifier == self.UNIQUE_IDENTIFIER:
                self.unique_identifier = pf.value
            elif pf.identifier == self.LOCAL_DATA_LINK_LAYER_ADDRESS:
                self.address = pf.value
            else:
                raise ValueError(f"Invalid parameter identifier: "
                                 f"{pf.identifier}")

        return index

    pass
