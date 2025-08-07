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


class SelectiveRejectField(object):
    """
    Options 3.2 and 3.3 - Multi-Selective Reject frames have information field
    """

    def __init__(self, system_information, n_r_list=None):
        self.si = system_information
        self.n_r_list = n_r_list
        return

    def __str__(self):
        if self.si.enabled_option_3_3:
            span_start = -1
            span_last = -1
            sorted_n_r_list = sorted(self.n_r_list)
            res_list = []
            for ii in range(len(sorted_n_r_list)):

                n_r_val = sorted_n_r_list[ii]

                # multi-selective reject
                if ii + 1 < len(sorted_n_r_list):
                    if sorted_n_r_list[ii + 1] == n_r_val + 1:
                        # the next value is consecutive to the current value,
                        # start a span list
                        if span_start == -1:
                            span_start = n_r_val
                        span_last = n_r_val
                        continue
                    elif span_start < span_last:
                        # the next value is not consecutive, complete the
                        # span list for the previous values
                        tmp1 = span_start
                        tmp2 = span_last
                        res_list.append(f"{tmp1}-{tmp2}")
                        span_start = -1
                        span_last = -1
                        # fall through to add a single value
                else:
                    # this is the last byte
                    if n_r_val == span_last + 1:  # n_r_val cannot possibly
                        # be zero because 0 is the lowest sequence number and
                        # would be in the control field N(R) field
                        # this is the last byte and it continues a span list
                        span_last = n_r_val
                    if span_start < span_last:
                        # complete the span list
                        tmp1 = span_start
                        tmp2 = span_last
                        res_list.append(f"{tmp1}-{tmp2}")
                        break

                res_list.append(f"{n_r_val}")
            res = f"<{', '.join([xx for xx in res_list])}>"
        elif self.si.enabled_option_3_2:
            res = f"<{', '.join([str(xx) for xx in self.n_r_list])}>"
        else:
            res = "<>"

        return res

    def to_bytes(self):
        """
        Annex G contains information field encoding
        :return:
        """
        res = b""

        if self.si.enabled_option_3_1 and not (self.si.enabled_option_3_2 or
                                               self.si.enabled_option_3_3):
            # option 3.1 SREJ does not support multi-selective reject
            return res

        if not isinstance(self.n_r_list, list):
            self.n_r_list = [self.n_r_list]

        sorted_n_r_list = sorted(self.n_r_list)

        span_start = -1
        span_last = -1
        for ii in range(len(sorted_n_r_list)):

            n_r_val = sorted_n_r_list[ii]

            if self.si.enabled_option_3_3:
                # multi-selective reject
                if ii + 1 < len(sorted_n_r_list):
                    if sorted_n_r_list[ii+1] == n_r_val + 1:
                        # the next value is consecutive to the current value,
                        # start a span list
                        if span_start == -1:
                            span_start = n_r_val
                        span_last = n_r_val
                        continue
                    elif span_start < span_last:
                        # the next value is not consecutive, complete the
                        # span list for the previous values
                        tmp1 = self._get_n_r_bytes(span_start, True)
                        tmp2 = self._get_n_r_bytes(span_last, True)
                        val = tmp1 + tmp2
                        res += val
                        span_start = -1
                        span_last = -1
                        # fall through to add a single value
                else:
                    # this is the last byte
                    if n_r_val == span_last + 1:  # n_r_val cannot possibly
                        # be zero because 0 is the lowest sequence number and
                        # would be in the control field N(R) field
                        # this is the last byte and it continues a span list
                        span_last = n_r_val
                    if span_start < span_last:
                        # complete the span list
                        tmp1 = self._get_n_r_bytes(span_start, True)
                        tmp2 = self._get_n_r_bytes(span_last, True)
                        val = tmp1 + tmp2
                        res += val
                        break

            val = self._get_n_r_bytes(n_r_val)
            res += val

        return res

    def from_bytes(self, data):
        self.n_r_list = []

        sn_len = 1
        if self.si.enabled_option_10_2:
            sn_len = 2
        elif self.si.enabled_option_10_3:
            sn_len = 4

        span_start = -1
        index = 0
        while index < len(data):
            # get the next N(R) from data
            if sn_len == 1:
                vali = data[index]
                if not self.si.enabled_option_10_1:
                    # modulo 8, not 128
                    vali = vali >> 4
            else:
                valb = data[index:index+sn_len]
                vali = int.from_bytes(valb, "little")

            if vali & 0x01:
                if span_start < 0:
                    span_start = vali >> 1
                else:
                    val = vali >> 1
                    self.n_r_list += list(range(span_start, val+1))
                    span_start = -1
            else:
                val = vali >> 1
                self.n_r_list.append(val)

            index += sn_len
            
        return index

    def _get_n_r_bytes(self, n_r_val, is_span=False):
        ispan = 0
        if is_span:
            ispan = 1

        # yes, these are supposed to be little byte order
        if self.si.enabled_option_10_1:
            # modulo 128 sequence numbers
            vali = n_r_val << 1 | ispan
            val = vali.to_bytes(1, "little")
        elif self.si.enabled_option_10_2:
            # modulo 32768 sequence numbers
            vali = n_r_val << 1 | ispan
            val = vali.to_bytes(2, "little")
        elif self.si.enabled_option_10_3:
            # modulo 2147483648 sequence numbers
            vali = n_r_val << 1 | ispan
            val = vali.to_bytes(4, "little")
        else:
            # module 0 - default
            vali = (n_r_val << 1 | ispan) << 4
            val = vali.to_bytes(1, "little")
        return val

    pass
