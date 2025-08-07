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


class UserDataField(object):
    """
    5.5.3.2.3 User data subfield encoding
    """

    # 5.5.3.2.3.1 Figure 14
    USER_DATA_ID = 0xff

    def __init__(self, data=b""):
        self.data = data
        return

    def to_bytes(self):
        if not self.data:
            return b""
        res = UserDataField.USER_DATA_ID.to_bytes(1, byteorder='big')
        res += self.data
        return res

    def from_bytes(self, data):
        if not data:
            return 0

        identifier = data[0]
        if identifier != UserDataField.USER_DATA_ID:
            raise ValueError("Invalid user data identifier")

        self.data = data[1:]
        return len(data)

    pass

