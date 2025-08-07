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

from iso13239 import class_designations
from iso13239 import data_communications
from iso13239 import data_station_role
from iso13239.system_information import SystemInformation
from .parameter_field import ParameterField


class ClassesOfProcedures(object):

    # 7.2.2 Table 16
    PI = 2  # parameter identifier
    PL = 2  # parameter length
    # Bit Numbers - minus 1 because the documentation is 1 indexed and we
    # want them zero indexed
    BALANCED_ABM = 1 - 1
    UNBALANCED_NRM_PRIMARY = 2 - 1
    UNBALANCED_NRM_SECONDARY = 3 - 1
    UNBALANCED_ARM_PRIMARY = 4 - 1
    UNBALANCED_ARM_SECONDARY = 5 - 1
    BALANCED_BCC = 8 - 1
    UNBALANCED_UCC_CONTROL = 9 - 1
    UNBALANCED_UCC_TRIBUTARY = 10 - 1
    TWO_WAY_ALTERNATE = 6 - 1
    TWO_WAY_SIMULTANEOUS = 7 - 1

    def __init__(self, hdlc_class_name=None, station_role=None,
                 data_communication=None):
        self.hdlc_class_name = None
        self.station_role = None
        self.data_communication = None

        self.balanced_abm = False
        self.unbalanced_nrm_primary = False
        self.unbalanced_nrm_secondary = False
        self.unbalanced_arm_primary = False
        self.unbalanced_arm_secondary = False
        self.balanced_bcc = False
        self.unbalanced_ucc_control = False
        self.unbalanced_ucc_tributary = False
        self.two_way_alternate = False
        self.two_way_simultaneous = False

        # all input arguments must be set, or none of them
        if (hdlc_class_name is None or station_role is None or
                data_communication is None):
            return

        all_classes = [class_designations.BAC, class_designations.BCC,
                       class_designations.UNC, class_designations.UAC,
                       class_designations.UCC]
        if hdlc_class_name not in all_classes:
            raise ValueError(f"hdlc_class_name {hdlc_class_name} is not defined")
        self.hdlc_class_name = hdlc_class_name

        all_roles = [data_station_role.PRIMARY, data_station_role.CONTROL,
                     data_station_role.SECONDARY, data_station_role.TRIBUTARY,
                     data_station_role.COMBINED, data_station_role.PEER, ]
        if station_role not in all_roles:
            raise ValueError(f"station_role {station_role} is not defined")
        self.station_role = station_role

        all_modes = [data_communications.TWO_WAY_ALTERNATE,
                     data_communications.TWO_WAY_SIMULTANEOUS]
        if data_communication not in all_modes:
            raise ValueError(f"data_communication {data_communication} is not "
                             f"defined")
        self.data_communication = data_communication

        if self.hdlc_class_name == class_designations.UNC:
            if self.station_role == data_station_role.PRIMARY:
                # 6.9 a) PRIMARY station shall receive all responses
                # for the UNBALANCED class
                self.unbalanced_nrm_primary = True
            elif self.station_role == data_station_role.SECONDARY:
                # 6.9 b) SECONDARY station shall receive all commands
                # for the UNBALANCED class
                self.unbalanced_nrm_secondary = True
            else:
                raise ValueError(f"station_role {self.station_role} invalid "
                                 f"for hdlc_class_name {self.hdlc_class_name}")
        elif self.hdlc_class_name == class_designations.UAC:
            if self.station_role == data_station_role.PRIMARY:
                # 6.9 a) PRIMARY station shall receive all responses
                # for the UNBALANCED class
                self.unbalanced_arm_primary = True
            elif self.station_role == data_station_role.SECONDARY:
                # 6.9 b) SECONDARY station shall receive all commands
                # for the UNBALANCED class
                self.unbalanced_arm_secondary = True
            else:
                raise ValueError(f"station_role {self.station_role} invalid "
                                 f"for hdlc_class_name {self.hdlc_class_name}")
        elif self.hdlc_class_name == class_designations.UCC:
            if self.station_role == data_station_role.CONTROL:
                # 6.9 d) CONTROL station shall receive all responses
                # for the UNBALANCED connectionless class
                self.unbalanced_ucc_control = True
            elif self.station_role == data_station_role.TRIBUTARY:
                # 6.9 e) TRIBUTARY station shall receive all commands
                # for the UNBALANCED connectionless class
                self.unbalanced_ucc_tributary = True
            else:
                raise ValueError(f"station_role {self.station_role} invalid "
                                 f"for hdlc_class_name {self.hdlc_class_name}")
        elif self.hdlc_class_name == class_designations.BCC:
            if self.station_role == data_station_role.PEER:
                # 6.9 f) PEER station shall receive all commands and
                # responses for the BALANCED connectionless class
                self.balanced_bcc = True
            else:
                raise ValueError(f"station_role {self.station_role} invalid "
                                 f"for hdlc_class_name {self.hdlc_class_name}")
        elif self.hdlc_class_name == class_designations.BAC:
            if self.station_role == data_station_role.COMBINED:
                # 6.9 c) COMBINED station shall receive all commands and
                # responses for the BALANCED class
                self.balanced_abm = True
            else:
                raise ValueError(f"station_role {self.station_role} invalid "
                                 f"for hdlc_class_name {self.hdlc_class_name}")

        if self.data_communication == data_communications.TWO_WAY_ALTERNATE:
            self.two_way_alternate = True
        elif self.data_communication == data_communications.TWO_WAY_SIMULTANEOUS:
            self.two_way_simultaneous = True
        else:
            raise ValueError(f"data_communication {self.data_communication} "
                             f"invalid")

        return

    def __str__(self):
        res = ""

        res_strs = []
        if self.balanced_abm:
            res_strs.append("balanced_abm")
        if self.unbalanced_nrm_primary:
            res_strs.append("unbalanced_nrm_primary")
        if self.unbalanced_nrm_secondary:
            res_strs.append("unbalanced_nrm_secondary")
        if self.unbalanced_arm_primary:
            res_strs.append("unbalanced_arm_primary")
        if self.unbalanced_arm_secondary:
            res_strs.append("unbalanced_arm_secondary")
        if self.balanced_bcc:
            res_strs.append("balanced_bcc")
        if self.unbalanced_ucc_control:
            res_strs.append("unbalanced_ucc_control")
        if self.unbalanced_ucc_tributary:
            res_strs.append("unbalanced_ucc_tributary")
        if self.two_way_alternate:
            res_strs.append("two_way_alternate")
        if self.two_way_simultaneous:
            res_strs.append("two_way_simultaneous")

        if res_strs:
            res = f"ClassOfProcedures({', '.join(res_strs)})"

        return res

    def to_bytes(self):
        val = 0
        if self.balanced_abm:
            val |= (1 << self.BALANCED_ABM)
        if self.unbalanced_nrm_primary:
            val |= (1 << self.UNBALANCED_NRM_PRIMARY)
        if self.unbalanced_nrm_secondary:
            val |= (1 << self.UNBALANCED_NRM_SECONDARY)
        if self.unbalanced_arm_primary:
            val |= (1 << self.UNBALANCED_ARM_PRIMARY)
        if self.unbalanced_arm_secondary:
            val |= (1 << self.UNBALANCED_ARM_SECONDARY)
        if self.balanced_bcc:
            val |= (1 << self.BALANCED_BCC)
        if self.unbalanced_ucc_control:
            val |= (1 << self.UNBALANCED_UCC_CONTROL)
        if self.unbalanced_ucc_tributary:
            val |= (1 << self.UNBALANCED_UCC_TRIBUTARY)
        if self.two_way_alternate:
            val |= (1 << self.TWO_WAY_ALTERNATE)
        if self.two_way_simultaneous:
            val |= (1 << self.TWO_WAY_SIMULTANEOUS)

        val_bytes = val.to_bytes(self.PL, "big")
        res = self.PI.to_bytes(1, "big")
        return res + val_bytes

    def from_bytes(self, data):
        val_gl = data[0]
        if val_gl != self.PI:
            raise ValueError(f"Invalid PI value: {val_gl}")

        val = int.from_bytes(data[1:1+self.PL], byteorder="big",
                             signed=False)
        if val & (1 << self.BALANCED_ABM):
            self.balanced_abm = True
        if val & (1 << self.UNBALANCED_NRM_PRIMARY):
            self.unbalanced_nrm_primary = True
        if val & (1 << self.UNBALANCED_NRM_SECONDARY):
            self.unbalanced_nrm_secondary = True
        if val & (1 << self.UNBALANCED_ARM_PRIMARY):
            self.unbalanced_arm_primary = True
        if val & (1 << self.UNBALANCED_ARM_SECONDARY):
            self.unbalanced_arm_secondary = True
        if val & (1 << self.BALANCED_BCC):
            self.balanced_bcc = True
        if val & (1 << self.UNBALANCED_UCC_CONTROL):
            self.unbalanced_ucc_control = True
        if val & (1 << self.UNBALANCED_UCC_TRIBUTARY):
            self.unbalanced_ucc_tributary = True
        if val & (1 << self.TWO_WAY_ALTERNATE):
            self.two_way_alternate = True
        if val & (1 << self.TWO_WAY_SIMULTANEOUS):
            self.two_way_simultaneous = True

        # assign the hdlc_class_name, station_role and data_communication values
        if self.unbalanced_nrm_primary:
            self.hdlc_class_name = class_designations.UNC
            self.station_role = data_station_role.PRIMARY
        elif self.unbalanced_nrm_secondary:
            self.hdlc_class_name = class_designations.UNC
            self.station_role = data_station_role.SECONDARY
        elif self.unbalanced_arm_primary:
            self.hdlc_class_name = class_designations.UAC
            self.station_role = data_station_role.PRIMARY
        elif self.unbalanced_arm_secondary:
            self.hdlc_class_name = class_designations.UAC
            self.station_role = data_station_role.SECONDARY
        elif self.unbalanced_ucc_control:
            self.hdlc_class_name = class_designations.UCC
            self.station_role = data_station_role.CONTROL
        elif self.unbalanced_ucc_tributary:
            self.hdlc_class_name = class_designations.UCC
            self.station_role = data_station_role.TRIBUTARY
        elif self.balanced_bcc:
            self.hdlc_class_name = class_designations.BCC
            self.station_role = data_station_role.PEER
        elif self.balanced_abm:
            self.hdlc_class_name = class_designations.BAC
            self.station_role = data_station_role.COMBINED
        else:
            print(f"ClassesOfProcedures error decoding class name/role",
                  file=sys.stderr)

        if self.two_way_alternate:
            self.data_communication = data_communications.TWO_WAY_ALTERNATE
        elif self.two_way_simultaneous:
            self.data_communication = data_communications.TWO_WAY_SIMULTANEOUS
        else:
            print(f"ClassesOfProcedures error decoding data communication",
                  file=sys.stderr)

        return 1 + self.PL

    pass


class HdlcOptionalFunctions(object):

    # 7.2.2 Table 16
    PI = 3  # parameter identifier
    PL = 5  # parameter length
    # Bit Numbers - minus 1 because the documentation is 1 indexed and we
    # want them zero indexed
    RESERVED_1 = 1 - 1
    REJ_CMD_RESP = 2 - 1
    SREJ_CMD_RESP = 3 - 1
    SREJ_CMD_RESP_MULTIPLE = 22 - 1
    SREJ_CMD_RESP_MULTIPLE_SPAN = 24 - 1
    UI_CMD_RESP = 4 - 1
    SIM_CMD_RIM_RESP = 5 - 1
    UP_CMD = 6 - 1
    BASIC_ADDRESS = 7 - 1
    EXTENDED_ADDRESS = 8 - 1
    DELETE_RESP = 9 - 1
    DELETE_CMD = 10 - 1
    MODULO_8 = 11 - 1
    MODULO_128 = 12 - 1
    MODULO_32768 = 25 - 1
    MODULO_2147483648 = 26 - 1
    RSET_CMD = 13 - 1
    TEST_CMD_RESP = 14 - 1
    RD_RESP = 15 - 1
    FCS_16 = 16 - 1
    FCS_32 = 17 - 1
    FCS_8 = 32 - 1
    SYNCRONOUS_TRANSMISSION = 18 - 1
    START_STOP_BASIC = 19 - 1
    START_STOP_FLOW_CONTROL = 20 - 1
    START_STOP_CONTROL_CHAR = 21 - 1
    SEVEN_BIT_DATA_PATH = 30 - 1
    SET_MODE_OPTIONAL_INFORMATION = 27 - 1
    UA_AND_DM_RESP_DISC_CMD = 28 - 1
    SABM_SNRM_SARM_SABME_SNRME_SARME = 29 - 1
    UIH_CMD_RESP = 23 - 1
    MULTIPLE_ADDRESS_FIELDS = 31 - 1
    FRAME_FORMAT_FIELD = 33 - 1
    SEGMENTATION = 34 - 1
    INHIBIT_INSERTION = 35 - 1
    START_STOP_INTRA_FRAME_TIMEOUT = 36 - 1
    HEADER_CHECK_SEQUENCE = 37 - 1

    def __init__(self, options_list=None, disconnected=False):

        # defaults are basic addressing, modulo 8 sequence number,
        # synchronous transmission and fcs 16
        self.basic_address = False
        self.mod_8 = False
        self.synchronous_transmission = False
        self.fcs_16 = False

        # these can be enabled through options
        self.rej = False
        self.srej_single = False
        self.srej_multiple = False
        self.srej_multiple_span_list = False
        self.ui = False
        self.sim_rim = False
        self.up = False
        self.extended_address = False
        self.delete_resp = False
        self.delete_cmd = False
        self.mod_128 = False
        self.mod_32k = False
        self.mod_2m = False
        self.rset = False
        self.test = False
        self.rd = False
        self.fcs_32 = False
        self.fcs_8 = False
        self.start_stop_basic = False
        self.start_stop_flow_control = False
        self.start_stop_control_character = False
        self.seven_bit_data_path = False
        self.set_mode = False
        self.ua_dm_disc = False
        self.uih = False
        self.sabm_snrm_sarm_sabme_snrme_sarme = False
        self.multiple_address_fields = False
        self.frame_format_field = False
        self.segmentation = False
        self.inhibit_insertion = False
        self.start_stop_timeout = False
        self.hcs = False

        all_options = {
            "2": "rej",
            "3.1": "srej_single",
            "3.2": "srej_multiple",
            "3.3": "srej_multiple_span_list",
            "4": "ui",
            "5": "sim_rim",
            "6": "up",
            "7": "extended_address",
            "8": "delete_resp",
            "9": "delete_cmd",
            "10": "mod_8",
            "10.1": "mod_128",
            "10.2": "mod_32k",
            "10.3": "mod_2m",
            "11": "rset",
            "12": "test",
            "13": "rd",
            "14": "fcs_16",
            "14.1": "fcs_32",
            "14.2": "fcs_8",
            "15": "synchronous_transmission",
            "15.1": "start_stop_basic",
            "15.2": "start_stop_flow_control",
            "15.3": "start_stop_control_character",
            "16": "seven_bit_data_path",
            "17": "set_mode",
            "18": "ua_dm_disc",
            "19": "sabm_snrm_sarm_sabme_snrme_sarme",
            "20": "uih",
            "21": "multiple_address_fields",
            "22": "frame_format_field",
            "23": "segmentation",
            "24": "inhibit_insertion",
            "25": "start_stop_timeout",
            "26": "hcs",
        }

        if options_list:
            for opt, var in all_options.items():
                if opt in options_list:
                    setattr(self, var, True)

        if self.extended_address:
            self.basic_address = False
        else:
            self.basic_address = True

        if (self.start_stop_basic or self.start_stop_flow_control or
                self.start_stop_control_character):
            self.synchronous_transmission = False
        else:
            self.synchronous_transmission = True

        return

    def __str__(self):
        res = ""

        res_str = []
        if self.rej:
            res_str.append("rej")
        if self.srej_single:
            res_str.append("srej_single")
        if self.srej_multiple:
            res_str.append("srej_multiple")
        if self.srej_multiple_span_list:
            res_str.append("srej_multiple_span_list")
        if self.ui:
            res_str.append("ui")
        if self.sim_rim:
            res_str.append("sim_rim")
        if self.up:
            res_str.append("up")
        if self.basic_address:
            res_str.append("basic_address")
        if self.extended_address:
            res_str.append("extended_address")
        if self.delete_resp:
            res_str.append("delete_resp")
        if self.delete_cmd:
            res_str.append("delete_cmd")
        if self.mod_8:
            res_str.append("mod_8")
        if self.mod_128:
            res_str.append("mod_128")
        if self.mod_32k:
            res_str.append("mod_32k")
        if self.mod_2m:
            res_str.append("mod_2m")
        if self.rset:
            res_str.append("rset")
        if self.test:
            res_str.append("test")
        if self.rd:
            res_str.append("rd")
        if self.fcs_16:
            res_str.append("fcs_16")
        if self.fcs_32:
            res_str.append("fcs_32")
        if self.fcs_8:
            res_str.append("fcs_8")
        if self.synchronous_transmission:
            res_str.append("synchronous_transmission")
        if self.start_stop_basic:
            res_str.append("start_stop_basic")
        if self.start_stop_flow_control:
            res_str.append("start_stop_flow_control")
        if self.start_stop_control_character:
            res_str.append("start_stop_control_character")
        if self.seven_bit_data_path:
            res_str.append("seven_bit_data_path")
        if self.set_mode:
            res_str.append("set_mode")
        if self.ua_dm_disc:
            res_str.append("ua_dm_disc")
        if self.sabm_snrm_sarm_sabme_snrme_sarme:
            res_str.append("sabm_snrm_sarm_sabme_snrme_sarme")
        if self.uih:
            res_str.append("uih")
        if self.multiple_address_fields:
            res_str.append("multiple_address_fields")
        if self.frame_format_field:
            res_str.append("frame_format_field")
        if self.segmentation:
            res_str.append("segmentation")
        if self.inhibit_insertion:
            res_str.append("inhibit_insertion")
        if self.start_stop_timeout:
            res_str.append("start_stop_timeout")
        if self.hcs:
            res_str.append("hcs")

        if res_str:
            res = f"HdlcOptionalFunctions({', '.join(res_str)})"

        return res

    def to_bytes(self):
        val = 0

        var_bit_pairs = [
            (self.rej, self.REJ_CMD_RESP),
            (self.srej_single, self.SREJ_CMD_RESP),
            (self.srej_multiple, self.SREJ_CMD_RESP_MULTIPLE),
            (self.srej_multiple_span_list, self.SREJ_CMD_RESP_MULTIPLE_SPAN),
            (self.ui, self.UI_CMD_RESP),
            (self.sim_rim, self.SIM_CMD_RIM_RESP),
            (self.up, self.UP_CMD),
            (self.basic_address, self.BASIC_ADDRESS),
            (self.extended_address, self.EXTENDED_ADDRESS),
            (self.delete_resp, self.DELETE_RESP),
            (self.delete_cmd, self.DELETE_CMD),
            (self.mod_8, self.MODULO_8),
            (self.mod_128, self.MODULO_128),
            (self.mod_32k, self.MODULO_32768),
            (self.mod_2m, self.MODULO_2147483648),
            (self.rset, self.RSET_CMD),
            (self.test, self.TEST_CMD_RESP),
            (self.rd, self.RD_RESP),
            (self.fcs_16, self.FCS_16),
            (self.fcs_32, self.FCS_32),
            (self.fcs_8, self.FCS_8),
            (self.synchronous_transmission, self.SYNCRONOUS_TRANSMISSION),
            (self.start_stop_basic, self.START_STOP_BASIC),
            (self.start_stop_flow_control, self.START_STOP_FLOW_CONTROL),
            (self.start_stop_control_character, self.START_STOP_CONTROL_CHAR),
            (self.seven_bit_data_path, self.SEVEN_BIT_DATA_PATH),
            (self.set_mode, self.SET_MODE_OPTIONAL_INFORMATION),
            (self.ua_dm_disc, self.UA_AND_DM_RESP_DISC_CMD),
            (self.sabm_snrm_sarm_sabme_snrme_sarme,
             self.SABM_SNRM_SARM_SABME_SNRME_SARME),
            (self.uih, self.UIH_CMD_RESP),
            (self.multiple_address_fields, self.MULTIPLE_ADDRESS_FIELDS),
            (self.frame_format_field, self.FRAME_FORMAT_FIELD),
            (self.segmentation, self.SEGMENTATION),
            (self.inhibit_insertion, self.INHIBIT_INSERTION),
            (self.start_stop_timeout, self.START_STOP_INTRA_FRAME_TIMEOUT),
            (self.hcs, self.HEADER_CHECK_SEQUENCE),
        ]

        for var, bits in var_bit_pairs:
            if var:
                val |= (1 << bits)

        val_bytes = val.to_bytes(self.PL, "big")
        res = self.PI.to_bytes(1, "big")
        return res + val_bytes

    def from_bytes(self, data):
        val_gl = data[0]
        if val_gl != self.PI:
            raise ValueError(f"Invalid PI value: {val_gl}")

        val = int.from_bytes(data[1:1+self.PL], byteorder="big",
                             signed=False)

        var_bit_pairs = [
            ("rej", self.REJ_CMD_RESP),
            ("srej_single", self.SREJ_CMD_RESP),
            ("srej_multiple", self.SREJ_CMD_RESP_MULTIPLE),
            ("srej_multiple_span_list", self.SREJ_CMD_RESP_MULTIPLE_SPAN),
            ("ui", self.UI_CMD_RESP),
            ("sim_rim", self.SIM_CMD_RIM_RESP),
            ("up", self.UP_CMD),
            ("basic_address", self.BASIC_ADDRESS),
            ("extended_address", self.EXTENDED_ADDRESS),
            ("delete_resp", self.DELETE_RESP),
            ("delete_cmd", self.DELETE_CMD),
            ("mod_8", self.MODULO_8),
            ("mod_128", self.MODULO_128),
            ("mod_32k", self.MODULO_32768),
            ("mod_2m", self.MODULO_2147483648),
            ("rset", self.RSET_CMD),
            ("test", self.TEST_CMD_RESP),
            ("rd", self.RD_RESP),
            ("fcs_16", self.FCS_16),
            ("fcs_32", self.FCS_32),
            ("fcs_8", self.FCS_8),
            ("synchronous_transmission", self.SYNCRONOUS_TRANSMISSION),
            ("start_stop_basic", self.START_STOP_BASIC),
            ("start_stop_flow_control", self.START_STOP_FLOW_CONTROL),
            ("start_stop_control_character", self.START_STOP_CONTROL_CHAR),
            ("seven_bit_data_path", self.SEVEN_BIT_DATA_PATH),
            ("set_mode", self.SET_MODE_OPTIONAL_INFORMATION),
            ("ua_dm_disc", self.UA_AND_DM_RESP_DISC_CMD),
            ("sabm_snrm_sarm_sabme_snrme_sarme",
             self.SABM_SNRM_SARM_SABME_SNRME_SARME),
            ("uih", self.UIH_CMD_RESP),
            ("multiple_address_fields", self.MULTIPLE_ADDRESS_FIELDS),
            ("frame_format_field", self.FRAME_FORMAT_FIELD),
            ("segmentation", self.SEGMENTATION),
            ("inhibit_insertion", self.INHIBIT_INSERTION),
            ("start_stop_timeout", self.START_STOP_INTRA_FRAME_TIMEOUT),
            ("hcs", self.HEADER_CHECK_SEQUENCE),
        ]

        for var, bits in var_bit_pairs:
            if val & (1 << bits):
                setattr(self, var, True)
            else:
                setattr(self, var, False)

        return 1 + self.PL

    def get_optional_functions(self):
        res_str = []
        if self.rej:
            res_str.append("2")
        if self.srej_single:
            res_str.append("3.1")
        if self.srej_multiple:
            res_str.append("3.2")
        if self.srej_multiple_span_list:
            res_str.append("3.3")
        if self.ui:
            res_str.append("4")
        if self.sim_rim:
            res_str.append("5")
        if self.up:
            res_str.append("6")
        if self.extended_address:
            res_str.append("7")
        if self.delete_resp:
            res_str.append("8")
        if self.delete_cmd:
            res_str.append("9")
        if self.mod_8:
            res_str.append("10")
        if self.mod_128:
            res_str.append("10.1")
        if self.mod_32k:
            res_str.append("10.2")
        if self.mod_2m:
            res_str.append("10.3")
        if self.rset:
            res_str.append("11")
        if self.test:
            res_str.append("12")
        if self.rd:
            res_str.append("13")
        if self.fcs_16:
            res_str.append("14")
        if self.fcs_32:
            res_str.append("14.1")
        if self.fcs_8:
            res_str.append("14.2")
        if self.synchronous_transmission:
            res_str.append("15")
        if self.start_stop_basic:
            res_str.append("15.1")
        if self.start_stop_flow_control:
            res_str.append("15.2")
        if self.start_stop_control_character:
            res_str.append("15.3")
        if self.seven_bit_data_path:
            res_str.append("16")
        if self.set_mode:
            res_str.append("17")
        if self.ua_dm_disc:
            res_str.append("18")
        if self.sabm_snrm_sarm_sabme_snrme_sarme:
            res_str.append("19")
        if self.uih:
            res_str.append("20")
        if self.multiple_address_fields:
            res_str.append("21")
        if self.frame_format_field:
            res_str.append("22")
        if self.segmentation:
            res_str.append("23")
        if self.inhibit_insertion:
            res_str.append("24")
        if self.start_stop_timeout:
            res_str.append("25")
        if self.hcs:
            res_str.append("26")
        return res_str

    pass


class HdlcParametersGroup(object):
    """
    5.5.3.2.2.2 Parameter field elements
    """

    # 5.5.3.2.2 Figure 12 - Group identifier encoding for data link layer
    # subfields
    GROUP_IDENTIFIER = 0x80
    GROUP_LENGTH = 2

    # 5.5.3.2.2.2 Tabel 10
    MAXIMUM_INFORMATION_FIELD_LENGTH_TX = 5
    MAXIMUM_INFORMATION_FIELD_LENGTH_RX = 6
    WINDOW_SIZE_K_TX = 7
    WINDOW_SIZE_K_RX = 8

    # 7.2.2 Table 14
    UNIQUE_IDENTIFIER = 1
    CLASS_OF_PROCEDURES = 2
    HDLC_OPTIONAL_FUNCTIONS = 3
    GROUP_ADDRESS = 4
    ACKNOWLEDGEMENT_TIMER = 9
    RETRANSMISSION_ATTEMPTS = 10
    REPLY_DELAY_TIMER = 11
    PORT_NUMBER = 12
    NUMBER_OF_PROTECTED_BITS_IN_UIH_FRAME = 13
    # 7.2.2 Table 16
    ADDRESS_FIELD_COUNT = 14
    SUPPORTED_FRAME_FORMAT_TYPES = 15
    INTRA_FRAME_TIME_OUT = 16

    def __init__(self, system_information, class_of_procedures_list=None,
                 hdlc_optional_functions_list=None,
                 operational_mode=None):
        self.system_information = system_information
        self.class_of_procedures_list = class_of_procedures_list
        if self.class_of_procedures_list is None:
            self.class_of_procedures_list = []
        self.hdlc_optional_functions_list = hdlc_optional_functions_list
        if self.hdlc_optional_functions_list is None:
            self.hdlc_optional_functions_list = []

        self.operational_mode = operational_mode

        self.unique_identifier = self.system_information.unique_identifier
        self.group_address_list = self.system_information.group_address_list
        self.max_information_field_len_tx = (
            self.system_information.maximum_information_field_len_tx)
        self.max_information_field_len_rx = (
            self.system_information.maximum_information_field_len_rx)
        self.window_size_tx = self.system_information.window_size_tx
        self.window_size_rx = self.system_information.window_size_rx
        self.ack_timer_ms = self.system_information.ack_timer_ms
        self.retransmission_attempts = (
            self.system_information.retransmission_attempts)
        self.reply_delay_ms = self.system_information.reply_delay_ms
        self.port_number = self.system_information.port_number
        self.number_of_protected_bits = (
            self.system_information.number_of_protected_bits)
        self.address_field_count = self.system_information.address_field_count
        self.supported_frame_format_types_list = (
            self.system_information.supported_frame_format_types_list)
        self.intra_frame_timeout_ms = (
            self.system_information.intra_frame_timeout_ms)
        return

    def to_bytes(self):

        res = b""
        if self.unique_identifier:
            _tmp = ParameterField(self.UNIQUE_IDENTIFIER,
                                  self.unique_identifier)
            res += _tmp.to_bytes()

        for cop in self.class_of_procedures_list:
            res += cop.to_bytes()

        for hof in self.hdlc_optional_functions_list:
            res += hof.to_bytes()

        for addr in self.group_address_list:
            _tmp = ParameterField(self.GROUP_ADDRESS, addr)
            res += _tmp.to_bytes()

        elements = [
            (self.MAXIMUM_INFORMATION_FIELD_LENGTH_TX,
             self.max_information_field_len_tx, 0),
            (self.MAXIMUM_INFORMATION_FIELD_LENGTH_RX,
             self.max_information_field_len_rx, 0),
            (self.WINDOW_SIZE_K_TX, self.window_size_tx, 0),
            (self.WINDOW_SIZE_K_RX, self.window_size_rx, 0),
            (self.ACKNOWLEDGEMENT_TIMER, self.ack_timer_ms, 0),
            (self.RETRANSMISSION_ATTEMPTS, self.retransmission_attempts, 0),
            (self.REPLY_DELAY_TIMER, self.reply_delay_ms, 0),
            (self.PORT_NUMBER, self.port_number, 2),
            (self.NUMBER_OF_PROTECTED_BITS_IN_UIH_FRAME,
             self.number_of_protected_bits, 0),
            (self.ADDRESS_FIELD_COUNT, self.address_field_count, 0),
        ]

        for pi, val, val_len in elements:
            if val:
                _tmp = ParameterField(pi, val, val_len)
                res += _tmp.to_bytes()

        if self.supported_frame_format_types_list:
            val = 0
            max_fft = 7
            if max(self.supported_frame_format_types_list) > max_fft:
                max_fft = 15
            for fft in self.supported_frame_format_types_list:
                # 10100000 - types 0 and 2
                # 1010000010000000 - types 0, 2 and 8
                val = val | (1 << (max_fft - fft))
            _tmp = ParameterField(self.SUPPORTED_FRAME_FORMAT_TYPES, val)
            res += _tmp.to_bytes()

        if self.intra_frame_timeout_ms:
            _tmp = ParameterField(self.INTRA_FRAME_TIME_OUT,
                                  self.intra_frame_timeout_ms, 2)
            res += _tmp.to_bytes()

        return res

    def __str__(self):
        res = ""

        res_str = []
        if self.unique_identifier:
            res_str.append(f"unique_identifier={self.unique_identifier}")

        for cop in self.class_of_procedures_list:
            res_str.append(f"{cop}")

        for hof in self.hdlc_optional_functions_list:
            res_str.append(f"{hof}")

        if self.group_address_list:
            addr_str = [f"{xx}" for xx in self.group_address_list]
            res_str.append(f"group_address_list={', '.join(addr_str)}")

        elements = [
            ("max_information_field_len_tx", self.max_information_field_len_tx),
            ("max_information_field_len_rx", self.max_information_field_len_rx),
            ("window_size_tx", self.window_size_tx),
            ("window_size_rx", self.window_size_rx),
            ("ack_timer_ms", self.ack_timer_ms),
            ("retransmission_attempts", self.retransmission_attempts),
            ("reply_delay_ms", self.reply_delay_ms),
            ("port_number", self.port_number),
            ("number_of_protected_bits", self.number_of_protected_bits),
            ("address_field_count", self.address_field_count),
        ]

        for pi, val in elements:
            if val:
                res_str.append(f"{pi}={val}")

        if self.supported_frame_format_types_list:
            fft_str = [f"{xx}" for xx in self.supported_frame_format_types_list]
            res_str.append(f"supported_frame_format_types={', '.join(fft_str)}")

        if self.intra_frame_timeout_ms:
            res_str.append(f"intra_frame_timeout_ms={self.intra_frame_timeout_ms}")

        if res_str:
            res = f"HdlcParameters({', '.join(res_str)})"

        return res

    def from_bytes(self, data):
        pf = ParameterField()

        # reset lists
        self.class_of_procedures_list = []
        self.hdlc_optional_functions_list = []
        self.group_address_list = []
        self.supported_frame_format_types_list = []

        index = 0
        while index < len(data):
            identifier = data[index]
            if identifier == self.INTRA_FRAME_TIME_OUT:
                res = pf.from_bytes(data[index:])
                self.intra_frame_timeout_ms = pf.value
            elif identifier == self.SUPPORTED_FRAME_FORMAT_TYPES:
                res = pf.from_bytes(data[index:])
                if pf.value_length == 1:
                    max_fft = 7
                elif pf.value_length == 2:
                    max_fft = 15
                else:
                    raise AssertionError(f"Value length is too long for "
                                         f"supported_frame_format_types_list")

                bitvals = pf.value
                for shift in range(max_fft, -1, -1):
                    ffmask = 0x0000 | 1 << shift
                    # 10100000 - types 0 and 2
                    # 1010000010000000 - types 0, 2 and 8
                    if bitvals & ffmask:
                        ffval = max_fft - shift
                        self.supported_frame_format_types_list.append(ffval)
            elif identifier == self.MAXIMUM_INFORMATION_FIELD_LENGTH_TX:
                res = pf.from_bytes(data[index:])
                self.max_information_field_len_tx = pf.value
            elif identifier == self.MAXIMUM_INFORMATION_FIELD_LENGTH_RX:
                res = pf.from_bytes(data[index:])
                self.max_information_field_len_rx = pf.value
            elif identifier == self.WINDOW_SIZE_K_TX:
                res = pf.from_bytes(data[index:])
                self.window_size_tx = pf.value
            elif identifier == self.WINDOW_SIZE_K_RX:
                res = pf.from_bytes(data[index:])
                self.window_size_rx = pf.value
            elif identifier == self.ACKNOWLEDGEMENT_TIMER:
                res = pf.from_bytes(data[index:])
                self.ack_timer_ms = pf.value
            elif identifier == self.RETRANSMISSION_ATTEMPTS:
                res = pf.from_bytes(data[index:])
                self.retransmission_attempts = pf.value
            elif identifier == self.REPLY_DELAY_TIMER:
                res = pf.from_bytes(data[index:])
                self.reply_delay_ms = pf.value
            elif identifier == self.PORT_NUMBER:
                res = pf.from_bytes(data[index:])
                self.port_number = pf.value
            elif identifier == self.NUMBER_OF_PROTECTED_BITS_IN_UIH_FRAME:
                res = pf.from_bytes(data[index:])
                self.number_of_protected_bits = pf.value
            elif identifier == self.ADDRESS_FIELD_COUNT:
                res = pf.from_bytes(data[index:])
                self.address_field_count = pf.value
            elif identifier == self.GROUP_ADDRESS:
                res = pf.from_bytes(data[index:])
                self.group_address_list.append(pf.value)
            elif identifier == self.UNIQUE_IDENTIFIER:
                res = pf.from_bytes(data[index:])
                self.unique_identifier = pf.value
            elif identifier == self.HDLC_OPTIONAL_FUNCTIONS:
                hof = HdlcOptionalFunctions()
                res = hof.from_bytes(data[index:])
                self.hdlc_optional_functions_list.append(hof)
            elif identifier == self.CLASS_OF_PROCEDURES:
                cop = ClassesOfProcedures()
                res = cop.from_bytes(data[index:])
                self.class_of_procedures_list.append(cop)
            else:
                raise ValueError(f"Invalid parameter identifier: "
                                 f"{identifier}")
            index += res

        return index

    pass
