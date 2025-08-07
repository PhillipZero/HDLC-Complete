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


class FrameRejectInformation(object):

    # 5.5.3.4.2 Frame reject (FRMR) response

    def __init__(self, system_information, rejected_control=0, n_s=0, n_r=0,
                 response_error=False, control_undefined_flag=False,
                 invalid_information_flag=False,
                 information_size_exceeded_flag=False, invalid_n_r_flag=False):
        self.si = system_information
        self.rejected_control = rejected_control
        self.n_s = n_s
        self.n_r = n_r
        self.response_error = response_error
        self.control_undefined_flag = control_undefined_flag
        self.invalid_information_flag = invalid_information_flag
        self.information_size_exceeded_flag = information_size_exceeded_flag
        self.invalid_n_r_flag = invalid_n_r_flag
        return

    def __str__(self):
        reject_list = []
        res = (f"FrameReject(rejected_control=0x{self.rejected_control:02x}, "
               f"N(S)={self.n_s}, C/R={self.response_error}, N(R)={self.n_r}")
        if self.control_undefined_flag:
            reject_list.append("invalid_command")
        if self.invalid_information_flag:
            reject_list.append("invalid_information")
        if self.information_size_exceeded_flag:
            reject_list.append("information_size_exceeded")
        if self.invalid_n_r_flag:
            reject_list.append("invalid_N(R)")
        res += ", ".join(reject_list)
        res += ")"
        return res

    def to_bytes(self):
        res = int.from_bytes(self.rejected_control.to_bytes(), "big")

        cr_val = 0
        if self.response_error:
            cr_val = 1

        ww = 0
        if self.control_undefined_flag:
            ww = 1

        xx = 0
        if self.invalid_information_flag:
            xx = 1

        yy = 0
        if self.information_size_exceeded_flag:
            yy = 1

        zz = 0
        if self.invalid_n_r_flag:
            zz = 1

        if self.si.enabled_option_10_1:
            # mod 128, 36 bits
            n_s = self.n_s & 0x7f
            n_r = self.n_r & 0x7f
            res = (res | n_s << 17 | cr_val << 24 | n_r << 25 |
                   ww << 32 | xx << 33 | yy << 34 | zz << 35)
            res_size = 5
        elif self.si.enabled_option_10_2:
            # mod 32,768, 68 bits
            n_s = self.n_s & 0x7fff
            n_r = self.n_r & 0x7fff
            res = (res | n_s << 33 | cr_val << 48 | n_r << 49 |
                   ww << 64 | xx << 65 | yy << 66 | zz << 67)
            res_size = 9
        elif self.si.enabled_option_10_3:
            # mod 2,147,483,648, eight bytes
            n_s = self.n_s & 0x7fffffff
            n_r = self.n_r & 0x7fffffff
            res = (res | n_s << 65 | cr_val << 96 | n_r << 97 |
                   ww << 128 | xx << 129 | yy << 130 | zz << 131)
            res_size = 17
        else:
            # mod 8, one byte
            n_s = self.n_s & 0x07
            n_r = self.n_r & 0x07
            res = (res | n_s << 9 | cr_val << 12 | n_r << 13 |
                   ww << 16 | xx << 17 | yy << 18 | zz << 19)
            res_size = 3

        res_bytes = res.to_bytes(res_size, "big")

        return res_bytes

    def from_bytes(self, data):
        res = int.from_bytes(data, "big")

        if len(data) == 3:
            self.rejected_control = res & 0x0ff
            self.n_s = (res >> 9) & 0x07
            self.response_error = (res >> 12) & 0x01
            self.n_r = (res >> 13) & 0x07
            self.control_undefined_flag = (res >> 16) & 0x01
            self.invalid_information_flag = (res >> 17) & 0x01
            self.information_size_exceeded_flag = (res >> 18) & 0x01
            self.invalid_n_r_flag = (res >> 19) & 0x01
        elif len(data) == 5:
            self.rejected_control = res & 0x0ffff
            self.n_s = (res >> 17) & 0x7f
            self.response_error = (res >> 24) & 0x01
            self.n_r = (res >> 25) & 0x7f
            self.control_undefined_flag = (res >> 32) & 0x01
            self.invalid_information_flag = (res >> 33) & 0x01
            self.information_size_exceeded_flag = (res >> 34) & 0x01
            self.invalid_n_r_flag = (res >> 35) & 0x01
        elif len(data) == 9:
            self.rejected_control = res & 0x0ffffffff
            self.n_s = (res >> 33) & 0x7fff
            self.response_error = (res >> 48) & 0x01
            self.n_r = (res >> 49) & 0x7fff
            self.control_undefined_flag = (res >> 64) & 0x01
            self.invalid_information_flag = (res >> 65) & 0x01
            self.information_size_exceeded_flag = (res >> 66) & 0x01
            self.invalid_n_r_flag = (res >> 67) & 0x01
        elif len(data) == 17:
            self.rejected_control = res & 0x0ffffffffffffffff
            self.n_s = (res >> 65) & 0x7fffffff
            self.response_error = (res >> 96) & 0x01
            self.n_r = (res >> 97) & 0x7fffffff
            self.control_undefined_flag = (res >> 128) & 0x01
            self.invalid_information_flag = (res >> 129) & 0x01
            self.information_size_exceeded_flag = (res >> 130) & 0x01
            self.invalid_n_r_flag = (res >> 131) & 0x01
        else:
            raise ValueError("Invalid data length")

        return len(data)

    pass
