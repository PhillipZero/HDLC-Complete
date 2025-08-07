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
from iso13239 import data_communications
from iso13239 import operational_mode as mode
from iso13239.control_field import ControlField


class ModeAndModulusGroup(object):
    """
    5.5.3.2.2.1 Mode and modulus
    """

    # 5.5.3.2.2 Figure 12 - Group identifier encoding for data link layer
    # subfields
    GROUP_IDENTIFIER = 0x81

    def __init__(self, data_communication=None, operational_mode=None,
                 sequence_number_mod=0):
        """

        :param data_communication: TWO_WAY_ALTERNATE or TWO_WAY_SIMULTANEOUS
        :param operational_mode: NRM, ARM or ABM
        :param sequence_number_mod: 8, 128, 32768 or 2147483648
        """
        self.twa = False
        self.tws = False

        self.nrm = False
        self.arm = False
        self.abm = False

        self.mod_8 = False
        self.mod_128 = False
        self.mod_32768 = False
        self.mod_2147483648 = False

        self.data_communication = data_communication
        self.operational_mode = operational_mode
        self.sequence_number_mod = sequence_number_mod

        if data_communication == data_communications.TWO_WAY_ALTERNATE:
            self.twa = True
        elif data_communication == data_communications.TWO_WAY_SIMULTANEOUS:
            self.tws = True

        if operational_mode == mode.NRM:
            self.nrm = True
        elif operational_mode == mode.ARM:
            self.arm = True
        elif operational_mode == mode.ABM:
            self.abm = True

        if sequence_number_mod == ControlField.MODULO_8:
            self.mod_8 = True
        elif sequence_number_mod == ControlField.MODULO_128:
            self.mod_128 = True
        elif sequence_number_mod == ControlField.MODULO_32768:
            self.mod_32768 = True
        elif sequence_number_mod == ControlField.MODULO_2147483648:
            self.mod_2147483648 = True
        return

    def __str__(self):
        res = ""

        res_str = []
        if self.data_communication:
            res_str.append(self.data_communication)

        if self.operational_mode:
            res_str.append(self.operational_mode)

        if self.sequence_number_mod:
            res_str.append(f"sequence_number_mod={self.sequence_number_mod}")

        if res_str:
            res = f"ModeAndModulus({', '.join(res_str)})"

        return res

    def to_bytes(self):
        mode_int = 0
        if self.twa:
            mode_int |= 0x02
        if self.tws:
            mode_int |= 0x04
        if self.nrm:
            mode_int |= 0x20
        if self.arm:
            mode_int |= 0x40
        if self.abm:
            mode_int |= 0x80

        mod_int = 0
        if self.mod_8:
            mod_int |= 0x80
        if self.mod_128:
            mod_int |= 0x40
        if self.mod_32768:
            mod_int |= 0x20
        if self.mod_2147483648:
            mod_int |= 0x10

        if mode_int == 0 and mod_int == 0:
            return b""

        res = mode_int.to_bytes(1, "big")
        res += mod_int.to_bytes(1, "big")

        return res

    def from_bytes(self, data):
        mode_int = data[0]
        mod_int = data[1]

        if mode_int & 0x02:
            self.twa = True
        else:
            self.twa = False
        if mode_int & 0x04:
            self.tws = True
        else:
            self.tws = False
        if mode_int & 0x20:
            self.nrm = True
        else:
            self.nrm = False
        if mode_int & 0x40:
            self.arm = True
        else:
            self.arm = False
        if mode_int & 0x80:
            self.abm = True
        else:
            self.abm = False

        if mod_int & 0x80:
            self.mod_8 = True
        else:
            self.mod_8 = False
        if mod_int & 0x40:
            self.mod_128 = True
        else:
            self.mod_128 = False
        if mod_int & 0x20:
            self.mod_32768 = True
        else:
            self.mod_32768 = False
        if mod_int & 0x10:
            self.mod_2147483648 = True
        else:
            self.mod_2147483648 = False

        if self.twa:
            self.data_communication = data_communications.TWO_WAY_ALTERNATE
        elif self.tws:
            self.data_communication = data_communications.TWO_WAY_SIMULTANEOUS

        if self.nrm:
            self.operational_mode = mode.NRM
        elif self.arm:
            self.operational_mode = mode.ARM
        elif self.abm:
            self.operational_mode = mode.ABM

        if self.mod_8:
            self.sequence_number_mod = ControlField.MODULO_8
        elif self.mod_128 :
            self.sequence_number_mod = ControlField.MODULO_128
        elif self.mod_32768:
            self.sequence_number_mod = ControlField.MODULO_32768
        elif self.mod_2147483648:
            self.sequence_number_mod = ControlField.MODULO_2147483648

        return 2  # number of bytes decoded

    pass
