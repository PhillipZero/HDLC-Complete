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
import sys

from .address_resolution import AddressResolution
from .data_link_layer_field import DataLinkLayerField
from .hdlc_parameters_group import HdlcParametersGroup
from .mode_and_modulus_group import ModeAndModulusGroup
from .user_defined_parameter_group import UserDefinedParametersGroup
from .user_data_field import UserDataField


class InformationField(object):

    # 5.5.3.2.1 Figure 11 General purpose format identifier subfield encoding
    # for mode setting frames
    GENERAL_PURPOSE_MODE_SETTING_FI = 0x81

    # 7.2.1 Format identifier subfield encoding
    GENERAL_PURPOSE_XID_FI = 0x82

    def __init__(self, system_information, dll_subfields=None,
                 format_identifier=GENERAL_PURPOSE_MODE_SETTING_FI,
                 user_data=b""):
        """

        :param dll_subfields: a list of DataLinkLayerField objects
        :param format_identifier:
        :param user_data:
        """
        self.si = system_information
        self.dll_subfields = []
        if dll_subfields:
            self.dll_subfields = dll_subfields
        # remove None dll_subfields
        self.dll_subfields = [xx for xx in self.dll_subfields if xx is not None]

        self.format_identifier = format_identifier

        self.user_data = user_data
        return

    def __str__(self):
        res = ""

        dll_strs = []
        for dl in self.dll_subfields:
            dll_strs.append(f"{dl}")

        if self.user_data:
            dll_strs.append(f"user_data={self.user_data}")

        if dll_strs:
            res = f"InformationField({', '.join(dll_strs)})"

        return res

    def get_address(self):
        """
        :return: non-zero value if successful, zero on failure
        """
        # look for it in the Address Resolution subfield
        for dl in self.dll_subfields:
            if dl.group_identifier == AddressResolution.GROUP_IDENTIFIER:
                adr = dl.parameters
                return adr.address

        # failed to find a unique identifier
        return 0

    def get_classes_of_procedures(self):
        """
        :return: returns the classes of procedures in the HDLC parameters
            elements of the DLL subfield, or empty list
        """
        # first check if the HDLC parameters group has the Identifier set,
        # if it does, that is the unique identifier
        for dl in self.dll_subfields:
            if dl.group_identifier == HdlcParametersGroup.GROUP_IDENTIFIER:
                hdlcp = dl.parameters
                return hdlcp.class_of_procedures_list
        return []

    def get_hdlc_parameters(self):
        """
        :return: returns the HDLC parameters DLL subfield, or empty list
        """
        # first check if the HDLC parameters group has the Identifier set,
        # if it does, that is the unique identifier
        for dl in self.dll_subfields:
            if dl.group_identifier == HdlcParametersGroup.GROUP_IDENTIFIER:
                hdlcp = dl.parameters
                return hdlcp
        return []

    def get_identifier(self):
        """
        7.3.2.3 collision of XID command frames

        compare local unique id vs remote in the HDLC parameters subfield
        if this subfield is not present, then the parameters remain the
        same (though there is no specification for how to resolve which
        station sends the response frame, so we are searching other
        subfields for a unique id value)

        :return: non-zero value if successful, zero on failure
        """
        # first check if the HDLC parameters group has the Identifier set,
        # if it does, that is the unique identifier
        for dl in self.dll_subfields:
            if dl.group_identifier == HdlcParametersGroup.GROUP_IDENTIFIER:
                hdlcp = dl.parameters
                if hdlcp.unique_identifier:
                    return hdlcp.unique_identifier

        # if we get this far then the unique identifier was not in the HDLC
        # paramters group, look for it in the Address Resolution subfield
        for dl in self.dll_subfields:
            if dl.group_identifier == AddressResolution.GROUP_IDENTIFIER:
                adr = dl.parameters
                if adr.unique_identifier:
                    return adr.unique_identifier

        # failed to find a unique identifier
        return 0

    def get_mode_and_modulus(self):
        for sf in self.dll_subfields:
            if sf is None:
                continue
            if sf.group_identifier == ModeAndModulusGroup.GROUP_IDENTIFIER:
                return sf.parameters
        return None

    def get_options(self):
        for sf in self.dll_subfields:
            if sf is None:
                continue
            if sf.group_identifier == HdlcParametersGroup.GROUP_IDENTIFIER:
                hdlcp = sf.parameters
                hofl = hdlcp.hdlc_optional_functions_list
                res_list = []
                for hh in hofl:
                    res_list.append(hh.get_optional_functions())
                return res_list
        return []

    def get_user_defined_parameters(self):
        for sf in self.dll_subfields:
            if sf is None:
                continue
            if sf.group_identifier == UserDefinedParametersGroup.GROUP_IDENTIFIER:
                return sf.parameters.parameter_set_identification
        return None

    def to_bytes(self):
        res = self.format_identifier.to_bytes(1, "big")

        # ensure there are no None dll_subfields
        self.dll_subfields = [xx for xx in self.dll_subfields if xx is not None]
        if not self.dll_subfields and not self.user_data:
            return b""

        # 7.2 data link layer subfields follow in ascending order
        # according to their GI values
        self.dll_subfields = sorted(self.dll_subfields,
                                    key=lambda xx: xx.group_identifier)

        for dll_sub in self.dll_subfields:
            res += dll_sub.to_bytes()

        if self.user_data:
            udf = UserDataField(self.user_data)
            res += udf.to_bytes()

        return res

    def from_bytes(self, data):
        if not data:
            print("InformationField: not data", file=sys.stderr)
            return 0

        # verify format identifier subfield
        val_fi = data[0]
        if val_fi != self.format_identifier:
            print("InformationField: not format_identifier", file=sys.stderr)
            return 0

        # regenerate the incoming dll and user data subfields
        index = 1  # skip 0, it is the format identifier
        while index < len(data):
            val_gi = data[index]
            dllf = DataLinkLayerField(self.si, val_gi)
            res = dllf.from_bytes(data[index:])
            if res == 0:
                break

            self.dll_subfields.append(dllf)
            index += res

        if index < len(data):
            ud = UserDataField()
            index += ud.from_bytes(data[index:])
            self.user_data = ud.data

        return index

    pass
