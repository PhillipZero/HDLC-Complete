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


class MultilinkParametersGroup(object):
    """
    7.2.2 Parameter field elements

    I can not find any information about HDLC multilink configuration or use.
    """

    # 7.2.2 Figure 21 - General purpose XID data link layer
    GROUP_IDENTIFIER = 0x88

    # 7.2.2 Table 14
    LOST_FRAME_TIMER = 1
    GROUP_BUSY_TIMER = 2
    RESET_CONFIRMATION_TIMER = 3
    MULTILINK_WINDOW_SIZE_TX = 4
    MULTILINK_WINDOW_SIZE_RX = 5
    GUARD_REGION_WINDOW_SIZE = 6
    MULTILINK_GROUP_SIZE = 7
    MULTILINK_GROUP_MEMBER = 8

    def __init__(self, lost_frame_timer=0, group_busy_timer=0, 
                 reset_confirmation_timer=0, multilink_window_size_tx=0, 
                 multilink_window_size_rx=0, guard_region_window_size=0, 
                 multilink_group_size=0, multilink_group_member=0):
        self.lost_frame_timer = lost_frame_timer
        self.group_busy_timer = group_busy_timer
        self.reset_confirmation_timer = reset_confirmation_timer
        self.multilink_window_size_tx = multilink_window_size_tx
        self.multilink_window_size_rx = multilink_window_size_rx
        self.guard_region_window_size = guard_region_window_size
        self.multilink_group_size = multilink_group_size
        self.multilink_group_member = multilink_group_member
        return

    def __str__(self):
        res = "MultilinkParameters(Not Supported)"
        return res

    def to_bytes(self):
        elements = [
            (self.LOST_FRAME_TIMER, self.lost_frame_timer, 0),
            (self.GROUP_BUSY_TIMER, self.group_busy_timer, 0),
            (self.RESET_CONFIRMATION_TIMER, self.reset_confirmation_timer, 0),
            (self.MULTILINK_WINDOW_SIZE_TX, self.multilink_window_size_tx, 2),
            (self.MULTILINK_WINDOW_SIZE_RX, self.multilink_window_size_rx, 2),
            (self.GUARD_REGION_WINDOW_SIZE, self.guard_region_window_size, 2),
            (self.MULTILINK_GROUP_SIZE, self.multilink_group_size, 1),
            (self.MULTILINK_GROUP_MEMBER, self.multilink_group_member, 4),
        ]

        res = b""

        for pi, val, val_len in elements:
            if val:
                _tmp = ParameterField(pi, val, val_len)
                res += _tmp.to_bytes()

        return res

    def from_bytes(self, data):
        pf = ParameterField()

        index = 0
        while index < len(data):
            res = pf.from_bytes(data[index:])
            index += res
            if pf.identifier == self.LOST_FRAME_TIMER:
                self.lost_frame_timer = pf.value
            elif pf.identifier == self.GROUP_BUSY_TIMER:
                self.group_busy_timer = pf.value
            elif pf.identifier == self.RESET_CONFIRMATION_TIMER:
                self.reset_confirmation_timer = pf.value
            elif pf.identifier == self.MULTILINK_WINDOW_SIZE_TX:
                self.multilink_window_size_tx = pf.value
            elif pf.identifier == self.MULTILINK_WINDOW_SIZE_RX:
                self.multilink_window_size_rx = pf.value
            elif pf.identifier == self.GUARD_REGION_WINDOW_SIZE:
                self.guard_region_window_size = pf.value
            elif pf.identifier == self.MULTILINK_GROUP_SIZE:
                self.multilink_group_size = pf.value
            elif pf.identifier == self.MULTILINK_GROUP_MEMBER:
                self.multilink_group_member = pf.value
            else:
                raise ValueError(f"Invalid parameter identifier: "
                                 f"{pf.identifier}")

        return index


    pass
