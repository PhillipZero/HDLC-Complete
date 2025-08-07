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


class FrameFormat(object):

    UNKNOWN = -2
    BASIC = -1

    MAX = 10  # Frame format types 0-8 + 1 for basic

    def __init__(self, frame_format=UNKNOWN, additional_length=0,
                 using_segmentation=False, segment=False):
        self._using_segmentation = using_segmentation

        self.format = frame_format
        self.message_segment = segment
        self.message_length = additional_length
        self.header_length = 0
        return

    def __repr__(self):
        res = f"FrameFormat(format="
        if self.format == FrameFormat.UNKNOWN:
            res += f"UNKNOWN"
        elif self.format == FrameFormat.BASIC:
            res += f"BASIC"
        else:
            res += (f"{self.format}, message_segment={self.message_segment}, "
                    f"message_length={self.message_length}")
        res += ")"
        return res

    def from_bytes(self, data):
        # 4.9 Frame Format field

        # reset previous values
        self.format = FrameFormat.UNKNOWN
        self.message_segment = False
        self.message_length = 0
        self.header_length = 0

        if len(data) == 0:
            return 0

        b0 = data[0]
        if b0 & 0x80 == 0:
            self.format = 0
            self.message_length = b0 & 0x7f
            self.header_length = 1
            return 1

        if len(data) < 2:
            return 0

        self.format = ((b0 & 0xf0) >> 4) - 7

        b1 = data[1]
        if 0 < self.format < 8:
            mask = 0x0f
            if self._using_segmentation:
                mask = 0x07
            l0 = b0 & mask
            self.message_length = (l0 << 8) | b1
            if b0 & 0x08 > 0:
                self.message_segment = True
            self.header_length = 2
            return 2

        if len(data) < 3:
            return 0

        b2 = data[2]
        if self.format == 8:
            mask = 0x1f
            if self._using_segmentation:
                mask = 0x0f
            l1 = b1 & mask
            self.message_length = (l1 << 8) | b2
            if b1 & 0x10 > 0:
                self.message_segment = True
            self.header_length = 3
            return 3

        return 0

    def to_bytes(self):
        res = b""

        if self.format < 0:
            # no frame format type
            self.header_length = 0
        elif self.format == 0:
            self.header_length = 1
            self.message_length += self.header_length
            if self.message_length < 5 or self.message_length > 127:
                raise ValueError(
                    f"Frame format type 0 total length must "
                    f"be 5 to 127 octets, not {self.message_length}")
            res = self.message_length.to_bytes(1, "big")
        elif 0 < self.format < 8:
            self.header_length = 2
            self.message_length += self.header_length
            if self.format == 1:
                if self.message_length < 5 or self.message_length > 4095:
                    raise ValueError(
                        f"Frame format type 1 total length "
                        f"must be 5 to 4095 octets, not {self.message_length}")
            elif self.format == 2:
                if (self.message_length < 5 or (self.message_length > 2047 and
                                         not self._using_segmentation)):
                    raise ValueError(
                        f"Frame format type 2 total length "
                        f"must be 5 to 2047 octets, not {self.message_length}")
            elif self.format == 3:
                if (self.message_length < 6 or (self.message_length > 2047 and
                                         not self._using_segmentation)):
                    raise ValueError(
                        f"Frame format type 3 total length "
                        f"must be 6 to 2047 octets, not {self.message_length}")

            segmentation_mask = 0xff
            if self._using_segmentation:  # use of segmentation
                segmentation_mask = 0xf7
            elif self.message_length >= pow(2, 11):
                raise ValueError(f"Message too large for frame format "
                                     f"{self.format}, length"
                                     f"={self.message_length}")

            if self.message_length >= pow(2, 11):
                # segmentation is required, need to split the information into
                # multiple messages
                self.message_segment = True
                this_len = pow(2, 11) - 1
                self.message_length = this_len
                seg_bit = 0x01
                byte1 = (0x80 |
                         ((self.format - 1) << 4) |
                         seg_bit << 3 |
                         ((this_len >> 8) & segmentation_mask))
                byte2 = this_len & 0x00ff
                res = (byte1.to_bytes(1, "big") +
                       byte2.to_bytes(1, "big"))
            else:
                byte1 = (0x80 | ((self.format - 1) << 4) |
                         ((self.message_length >> 8) & segmentation_mask))
                byte2 = self.message_length & 0x00ff
                res = (byte1.to_bytes(1, "big") +
                       byte2.to_bytes(1, "big"))
        elif self.si.enabled_option_22 and self.format == 8:
            self.header_length = 3
            self.message_length += self.header_length
            segmentation_mask = 0x1f
            if self._using_segmentation:  # use of segmentation
                segmentation_mask = 0x0f

            if self.message_length >= pow(2, 12):
                # segmentation is required, need to split the information into
                # multiple messages
                self.message_segment = True
                this_len = pow(2, 12) - 1
                self.message_length = this_len
                seg_bit = 0x01
                byte1 = 0xf0
                byte2 = seg_bit << 4 | ((this_len >> 8) &
                                        segmentation_mask)
                byte3 = this_len & 0x0000ff
                res = (byte1.to_bytes(1, "big") +
                       byte2.to_bytes(1, "big") +
                       byte3.to_bytes(1, "big"))
            else:
                byte1 = 0xf0
                byte2 = ((self.message_length >> 8) & segmentation_mask)
                byte3 = self.message_length & 0x0000ff
                res = (byte1.to_bytes(1, "big") +
                       byte2.to_bytes(1, "big") +
                       byte3.to_bytes(1, "big"))
        else:
            raise Exception(f"Unsupported frame format type "
                            f"{self.format}")
        
        return res
