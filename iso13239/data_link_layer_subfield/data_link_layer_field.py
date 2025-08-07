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
from .address_resolution import AddressResolution
from .hdlc_parameters_group import HdlcParametersGroup
from .mode_and_modulus_group import ModeAndModulusGroup
from .multilink_parameter_group import MultilinkParametersGroup
from .user_defined_parameter_group import UserDefinedParametersGroup


class DataLinkLayerField(object):

    def __init__(self, system_information, group_identifier, parameters=None):
        self.si = system_information
        self.group_identifier = group_identifier
        self.parameters = parameters
        return

    def __str__(self):
        res = ""

        if self.parameters:
            res = f"DataLinkLayerField({self.parameters})"

        return res

    def to_bytes(self):
        if not self.parameters:
            return b""

        res_p = self.parameters.to_bytes()
        if not res_p:
            return b""

        # 7.2.2 The group length is expressed as a two-octect binary number
        group_len = 2
        if self.group_identifier == ModeAndModulusGroup.GROUP_IDENTIFIER:
            # 5.5.3.2.2.1 Mode and modulus
            group_len = 1
        param_len = len(res_p)
        param_len_bytes = param_len.to_bytes(group_len, "big")

        gi_bytes = self.group_identifier.to_bytes(1, "big")

        res = gi_bytes + param_len_bytes + res_p
        return res

    def from_bytes(self, data):
        if self.group_identifier == 0xff:
            # this is a user data field, not a DLL subfield
            return 0

        # get the group identifier subfield, make sure it matches
        val_gi = data[0]
        if val_gi != self.group_identifier:
            return 0

        # 7.2.2 The group length is expressed as a two-octect binary number
        group_len = 2
        if val_gi == ModeAndModulusGroup.GROUP_IDENTIFIER:
            # 5.5.3.2.2.1 Mode and modulus
            group_len = 1

        index = 1  # skip the group identifier
        val_gl = int.from_bytes(data[index:index+group_len], "big",
                                signed=False)
        index_start = index + group_len
        index_end = index_start + val_gl
        dll_bytes = data[index_start:index_end]

        if val_gi == AddressResolution.GROUP_IDENTIFIER:
            param = AddressResolution()
        elif val_gi == HdlcParametersGroup.GROUP_IDENTIFIER:
            param = HdlcParametersGroup(self.si)
        elif val_gi == ModeAndModulusGroup.GROUP_IDENTIFIER:
            param = ModeAndModulusGroup()
        elif val_gi == MultilinkParametersGroup.GROUP_IDENTIFIER:
            param = MultilinkParametersGroup()
        elif val_gi == UserDefinedParametersGroup.GROUP_IDENTIFIER:
            param = UserDefinedParametersGroup()
        else:
            return 0

        index = param.from_bytes(dll_bytes)
        self.parameters = param

        return index_start + index

    pass
