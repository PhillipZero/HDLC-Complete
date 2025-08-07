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
import copy
import random
import sys
import yaml

from iso13239 import class_designations
from iso13239 import data_communications
from iso13239 import data_station_role
from iso13239 import operational_mode


class SystemInformation(object):

    ALLOWED_OPTIONS = {
        class_designations.UNC: ["1", "2", "3.1", "3.2", "3.3", "4", "5",
                                 "6", "7", "8", "9", "10", "10.1", "10.2",
                                 "10.3", "12", "13", "14", "14.1", "14.2", "15",
                                 "15.1", "15.2", "15.3", "16", "17", "18", "19",
                                 "20", "21", "22", "23", "24", "25", "26"],
        class_designations.UAC: ["1", "2", "3.1", "3.2", "3.3", "4", "5", "6",
                                 "7", "8", "9", "10", "10.1", "10.2", "10.3",
                                 "12", "13", "14", "14.1", "14.2", "15", "15.1",
                                 "15.2", "15.3", "16", "17", "18", "19",
                                 "20", "21", "22", "23", "24", "25", "26"],
        class_designations.BAC: ["1", "2", "3.1", "3.2", "3.3", "4", "5", "6",
                                 "7", "8", "9", "10", "10.1", "10.2", "10.3",
                                 "11", "12", "13", "14", "14.1", "14.2", "15",
                                 "15.1", "15.2", "15.3", "16", "17", "18", "19",
                                 "20", "21", "22", "23", "24", "25", "26"],
        class_designations.UCC: ["1", "5", "6", "7", "10", "12", "14",
                                 "14.1", "14.2", "15", "15.1", "15.2", "15.3",
                                 "20", "21", "22", "23", "24", "25", "26"],
        class_designations.BCC: ["1", "5", "6", "7", "10", "12", "14", "14.1",
                                 "14.2", "15", "15.1", "15.2", "15.3", "16",
                                 "20", "21", "22", "23", "24", "25", "26"],
    }

    # default number of frames to hold
    DEFAULT_WINDOW_SIZE_FRAMES = 7

    # default retry timeout value
    DEFAULT_RETRY_TIMEOUT_MS = 2000

    # default time to wait before sending a S frame response
    DEFAULT_REPLY_DELAY_MS = 100

    # default number of addresses is 1, may be changed when using Option 21
    DEFAULT_ADDRESS_FIELD_COUNT = 1

    # default number of times to retry sending frames if not acknowledged
    MAXIMUM_RETRANSMISSION_ATTEMPTS = 4

    def __init__(self):
        # the following variables are read from the configuration file
        # list of designation, station_role, and data_communcation
        self.class_of_procedures = []
        self.options = []
        self.unique_identifier = 0
        self.group_address_list = []
        # used by the NetworkLayer
        self.maximum_information_field_len_tx = 0
        self.maximum_information_field_len_rx = 0
        self.window_size_tx = 0
        self.window_size_rx = 0
        self.ack_timer_ms = 0
        self.retransmission_attempts = 0
        self.reply_delay_ms = 0
        self.port_number = 0
        self.number_of_protected_bits = 0
        # used by the DLL
        self.address_field_count = 0
        self.supported_frame_format_types_list = []
        self.support_frame_format_only = False
        self.intra_frame_timeout_ms = 0

        self.ack_every_n_frames = False

        # these variables are agreed upon through the XID exchange, or set
        # in the configuration file, if Option 1 (XID) is not used.
        self.hdlc_class_name = ""
        self.designation = self.hdlc_class_name  # alias
        self.station_role = ""
        self.operational_mode = ""
        self.disconnected_mode = ""
        self.address = 0
        self.enabled_option_1 = False
        self.enabled_option_2 = False
        self.enabled_option_3_1 = False
        self.enabled_option_3_2 = False
        self.enabled_option_3_3 = False
        self.enabled_option_4 = False
        self.enabled_option_5 = False
        self.enabled_option_6 = False
        self.enabled_option_7 = False
        self.enabled_option_8 = False
        self.enabled_option_9 = False
        self.enabled_option_10 = False
        self.enabled_option_10_1 = False
        self.enabled_option_10_2 = False
        self.enabled_option_10_3 = False
        self.enabled_option_11 = False
        self.enabled_option_12 = False
        self.enabled_option_13 = False
        self.enabled_option_14 = False
        self.enabled_option_14_1 = False
        self.enabled_option_14_2 = False
        self.enabled_option_15 = False
        self.enabled_option_15_1 = False
        self.enabled_option_15_2 = False
        self.enabled_option_15_3 = False
        self.enabled_option_16 = False
        self.enabled_option_17 = False
        self.enabled_option_18 = False
        self.enabled_option_19 = False
        self.enabled_option_20 = False
        self.enabled_option_21 = False
        self.enabled_option_22 = False
        self.enabled_option_23 = False
        self.enabled_option_24 = False
        self.enabled_option_25 = False
        self.enabled_option_26 = False
        self.enabled_frame_format = -1

        # keep a record of starting values
        self.starting_values = None
        return

    def __str__(self):
        res = (f"SystemInformation({self.hdlc_class_name}, {self.station_role}, "
               f"{self.operational_mode}/{self.disconnected_mode}, "
               f"address={self.address}, ")

        str_list = []
        if self.class_of_procedures:
            tmp_list = []
            for cop in self.class_of_procedures:
                tmp_list.append(f"{cop}")
            str_list.append(f"class_of_procedures={','.join(tmp_list)}")
        if self.options:
            tmp_list = []
            for cop in self.options:
                tmp_list.append(f"{sorted(cop)}")
            str_list.append(f"options={','.join(tmp_list)}")
        if self.unique_identifier:
            str_list.append(f"unique_identifier={self.unique_identifier}")
        if self.group_address_list:
            str_list.append(f"group_address_list={','.join(self.group_address_list)}")

        res += ", ".join(str_list)
        res += ", "

        res += (f"maximum_information_field_len_tx/rx="
                f"{self.maximum_information_field_len_tx}/"
                f"{self.maximum_information_field_len_rx}, "
                f"window_size_tx/rx="
                f"{self.window_size_tx}/{self.window_size_rx}, "
                f"ack_timer_ms={self.ack_timer_ms}, "
                f"retransmission_attempts={self.retransmission_attempts}, "
                f"reply_delay_ms={self.reply_delay_ms}, "
                f"number_of_protected_bits={self.number_of_protected_bits}, "
                f"address_field_count={self.address_field_count}, "
                f"supported_frame_format={self.supported_frame_format_types_list}, "
                f"support_frame_format_only={self.support_frame_format_only}, "
                f"intra_frame_timeout_ms={self.intra_frame_timeout_ms}, "
                f"ack_every_n_frames={self.ack_every_n_frames}, "
                )

        enabled_list = []
        if self.enabled_option_1:
            enabled_list.append("1")
        if self.enabled_option_2:
            enabled_list.append("2")
        if self.enabled_option_3_1:
            enabled_list.append("3.1")
        if self.enabled_option_3_2:
            enabled_list.append("3.2")
        if self.enabled_option_3_3:
            enabled_list.append("3.3")
        if self.enabled_option_4:
            enabled_list.append("4")
        if self.enabled_option_5:
            enabled_list.append("5")
        if self.enabled_option_6:
            enabled_list.append("6")
        if self.enabled_option_7:
            enabled_list.append("7")
        if self.enabled_option_8:
            enabled_list.append("8")
        if self.enabled_option_9:
            enabled_list.append("9")
        if self.enabled_option_10:
            enabled_list.append("10")
        if self.enabled_option_10_1:
            enabled_list.append("10.1")
        if self.enabled_option_10_2:
            enabled_list.append("10.2")
        if self.enabled_option_10_3:
            enabled_list.append("10.3")
        if self.enabled_option_11:
            enabled_list.append("11")
        if self.enabled_option_12:
            enabled_list.append("12")
        if self.enabled_option_13:
            enabled_list.append("13")
        if self.enabled_option_14:
            enabled_list.append("14")
        if self.enabled_option_14_1:
            enabled_list.append("14.1")
        if self.enabled_option_14_2:
            enabled_list.append("14.2")
        if self.enabled_option_15:
            enabled_list.append("15")
        if self.enabled_option_15_1:
            enabled_list.append("15.1")
        if self.enabled_option_15_2:
            enabled_list.append("15.2")
        if self.enabled_option_15_3:
            enabled_list.append("15.3")
        if self.enabled_option_16:
            enabled_list.append("16")
        if self.enabled_option_17:
            enabled_list.append("17")
        if self.enabled_option_18:
            enabled_list.append("18")
        if self.enabled_option_19:
            enabled_list.append("19")
        if self.enabled_option_20:
            enabled_list.append("20")
        if self.enabled_option_21:
            enabled_list.append("21")
        if self.enabled_option_22:
            enabled_list.append("22")
        if self.enabled_option_23:
            enabled_list.append("23")
        if self.enabled_option_24:
            enabled_list.append("24")
        if self.enabled_option_25:
            enabled_list.append("25")
        if self.enabled_option_26:
            enabled_list.append("26")

        res += f"enabled options={enabled_list}"

        if self.enabled_frame_format >= 0:
            res += f", enabed_frame_format={self.enabled_frame_format}"

        res += ")"
        return res

    def read(self, filename):
        file_data = ""
        with open(filename, "r") as fd:
            file_data = fd.read()

        data = yaml.load(file_data, yaml.Loader)

        self.class_of_procedures = []
        cops = data.get("class_of_procedures", [])
        for cops_entry in cops:
            all_classes = [class_designations.BAC, class_designations.BCC,
                           class_designations.UNC, class_designations.UAC,
                           class_designations.UCC]
            designation = cops_entry.get("designation", "").upper()
            if designation not in all_classes:
                print(f"Error reading {filename}: unknown designation value: "
                      f"{designation}", file=sys.stderr)
                return False

            all_roles = [data_station_role.PRIMARY, data_station_role.CONTROL,
                         data_station_role.SECONDARY, data_station_role.TRIBUTARY,
                         data_station_role.COMBINED, data_station_role.PEER, ]
            role = cops_entry.get("station_role", "").lower()
            if role not in all_roles:
                print(f"Error reading {filename}: unknown station role value: "
                      f"{role}", file=sys.stderr)
                return False

            all_modes = [data_communications.TWO_WAY_ALTERNATE,
                         data_communications.TWO_WAY_SIMULTANEOUS]
            comms = cops_entry.get("data_communication", "").upper()
            if comms not in all_modes:
                print(f"Error reading {filename}: unknown data communication "
                      f"value: {comms}", file=sys.stderr)
                return False

            self.class_of_procedures.append((designation, role, comms))

        self.options = []
        opts = data.get("optional_functions", [])
        for opts_entry in opts:
            self.options.append(opts_entry)

        self.unique_identifier = data.get("unique_identifier", 0)
        # if UID is unspecified or zero, generate one
        if not self.unique_identifier:
            self.unique_identifier = random.randint(1, 2**32)

        self.address = data.get("address", 0)
        if not self.address:
            # 8.2 choose address in range from 2 to 253
            self.address = random.randint(2, 253)

        self.group_address_list = data.get("group_addresses", None)
        if not self.group_address_list:
            self.group_address_list = list()

        # default value of 0 means unlimited
        _n_bits = data.get("maximum_information_field_length_bits_rx", 0)
        _n_bytes = _n_bits // 8
        if _n_bits % 8:
            _n_bytes += 1
        self.maximum_information_field_len_rx = _n_bytes

        _n_bits = data.get("maximum_information_field_length_bits_tx", 0)
        _n_bytes = _n_bits // 8
        if _n_bits % 8:
            _n_bytes += 1
        self.maximum_information_field_len_tx = _n_bytes

        self.window_size_rx = data.get("window_size_frames_rx",
            SystemInformation.DEFAULT_WINDOW_SIZE_FRAMES)
        self.window_size_tx = data.get("window_size_frames_tx",
            SystemInformation.DEFAULT_WINDOW_SIZE_FRAMES)

        # wait for acknowledgement timer, if it expires before an ACK
        # arrives, the frame will be retransmitted
        self.ack_timer_ms = data.get("ack_timer_ms",
                                     SystemInformation.DEFAULT_RETRY_TIMEOUT_MS)

        # maximum number of retransmission attempts of a frame, if the
        # number of retransmissions of a frame reaches this value the link
        # will be considered disconnected
        self.retransmission_attempts = data.get("retransmission_attempts",
            SystemInformation.MAXIMUM_RETRANSMISSION_ATTEMPTS)

        # maximum delay in generating an acknowledgement of a received frame
        self.reply_delay_ms = data.get("reply_delay_ms",
                                       SystemInformation.DEFAULT_REPLY_DELAY_MS)

        # used with multilink, not something we deal with
        self.port_number = data.get("port_number", 0)

        # used by option 20
        self.number_of_protected_bits = data.get("number_of_protected_bits", 0)

        # used by option 21
        self.address_field_count = data.get("address_field_count",
            SystemInformation.DEFAULT_ADDRESS_FIELD_COUNT)
        if self.address_field_count <= 0:
            # do not let it be zero
            self.address_field_count = (
                SystemInformation.DEFAULT_ADDRESS_FIELD_COUNT)

        # used by option 22
        self.supported_frame_format_types_list = data.get(
            "supported_frame_format_types", None)
        # if there are no supported_frame_format_type list or this node also
        # supports basic-mode frames then begin with basic-mode
        if not self.supported_frame_format_types_list:
            self.supported_frame_format_types_list = list()
        else:
            self.enabled_frame_format = (
                self.supported_frame_format_types_list)[0]

        self.support_frame_format_only = data.get(
            "support_frame_format_only", False)
        if not self.support_frame_format_only:
            self.enabled_frame_format = -1

        # used by option 25
        # maximum time between transmitted octets
        self.intra_frame_timeout_ms = data.get("intra_frame_timeout_ms", 0)

        self.ack_every_n_frames = data.get("ack_every_n_frames", 0)

        self.starting_values = copy.copy(self)
        verify_system_information(self.starting_values)
        return True

    def use_operational_mode(self, op_mode):
        for index in range(len(self.class_of_procedures)):
            _verify_class_of_procedures(self, index)
            if self.operational_mode == op_mode:
                return True
        return False

    pass


def verify_system_information(si, logger=None):
    # begin using the default/first class of procedures entry
    for ii in reversed(range(len(si.class_of_procedures))):
        _verify_class_of_procedures(si, ii)

    # begin using the default/first set of options, if there are multiple
    # of the same option type enabled, use the default/first value
    if si.options:
        for opt in si.options[0]:
            if opt == "1":
                si.enabled_option_1 = True
            elif opt == "2":
                si.enabled_option_2 = True
            elif opt == "3.1" and not (si.enabled_option_3_2 or
                                       si.enabled_option_3_3):
                si.enabled_option_3_1 = True
            elif opt == "3.2" and not (si.enabled_option_3_1 or
                                       si.enabled_option_3_3):
                si.enabled_option_3_2 = True
            elif opt == "3.3" and not (si.enabled_option_3_1 or
                                       si.enabled_option_3_2):
                si.enabled_option_3_3 = True
            elif opt == "4":
                si.enabled_option_4 = True
            elif opt == "5":
                si.enabled_option_5 = True
            elif opt == "6":
                si.enabled_option_6 = True
            elif opt == "7":
                si.enabled_option_7 = True
            elif opt == "8":
                si.enabled_option_8 = True
            elif opt == "9":
                si.enabled_option_9 = True
            elif opt == "10" and not (si.enabled_option_10 or
                                      si.enabled_option_10_2 or
                                      si.enabled_option_10_3):
                si.enabled_option_10 = True
            elif opt == "10.1" and not (si.enabled_option_10 or
                                        si.enabled_option_10_2 or
                                        si.enabled_option_10_3):
                si.enabled_option_10_1 = True
            elif opt == "10.2" and not (si.enabled_option_10 or
                                        si.enabled_option_10_1 or
                                        si.enabled_option_10_3):
                si.enabled_option_10_2 = True
            elif opt == "10.3" and not (si.enabled_option_10 or
                                        si.enabled_option_10_1 or
                                        si.enabled_option_10_2):
                si.enabled_option_10_3 = True
            elif opt == "11":
                si.enabled_option_11 = True
            elif opt == "12":
                si.enabled_option_12 = True
            elif opt == "13":
                si.enabled_option_13 = True
            elif opt == "14" and not si.enabled_option_14_2:
                # 7.4 FCS-16 can be enabled at the same time as FCS-32
                si.enabled_option_14 = True
            elif opt == "14.1" and not si.enabled_option_14_2:
                # 7.4 FCS-32 can be enabled at the same time as FCS-16
                si.enabled_option_14_1 = True
            elif opt == "14.2" and not (si.enabled_option_14 or
                                        si.enabled_option_14_1):
                si.enabled_option_14_2 = True
            elif opt == "15" and not (si.enabled_option_15_1 or
                                      si.enabled_option_15_2 or
                                      si.enabled_option_15_3):
                si.enabled_option_15 = True
            elif opt == "15.1" and not (si.enabled_option_15 or
                                        si.enabled_option_15_2 or
                                        si.enabled_option_15_3):
                si.enabled_option_15_1 = True
            elif opt == "15.2" and not (si.enabled_option_15 or
                                        si.enabled_option_15_1 or
                                        si.enabled_option_15_3):
                si.enabled_option_15_2 = True
            elif opt == "15.3" and not (si.enabled_option_15 or
                                        si.enabled_option_15_1 or
                                        si.enabled_option_15_2):
                si.enabled_option_15_3 = True
            elif opt == "16":
                si.enabled_option_16 = True
            elif opt == "17":
                si.enabled_option_17 = True
            elif opt == "18":
                si.enabled_option_18 = True
            elif opt == "19":
                si.enabled_option_19 = True
            elif opt == "20":
                si.enabled_option_20 = True
            elif opt == "21":
                si.enabled_option_21 = True
            elif opt == "22":
                si.enabled_option_22 = True
            elif opt == "23":
                si.enabled_option_23 = True
            elif opt == "24":
                si.enabled_option_24 = True
            elif opt == "25":
                si.enabled_option_25 = True
            elif opt == "26":
                si.enabled_option_26 = True

    # set the default values
    if (not si.enabled_option_10_1 and not si.enabled_option_10_2 and
            not si.enabled_option_10_3):
        si.enabled_option_10 = True

    # FCS
    if not si.enabled_option_14_1 and not si.enabled_option_14_2:
        si.enabled_option_14 = True

    # transparency
    if (not si.enabled_option_15_1 and not si.enabled_option_15_2 and
            not si.enabled_option_15_3):
        si.enabled_option_15 = True

    # for each set of options, make sure the default values are present if
    # the alternatives are not set
    for idx in range(len(si.options)):
        opt_list = si.options[idx]
        add_opt = []
        if (not si.enabled_option_10_1 and not si.enabled_option_10_2 and
                not si.enabled_option_10_3):
            add_opt.append("10")

        # FCS
        if not si.enabled_option_14_1 and not si.enabled_option_14_2:
            add_opt.append("14")

        # transparency
        if (not si.enabled_option_15_1 and not si.enabled_option_15_2 and
                not si.enabled_option_15_3):
            add_opt.append("15")

        opt_list += add_opt
        si.options[idx] = list(set(opt_list))

    # set default configuration values, if not set
    # sequence number modulo
    if (not si.enabled_option_10_1 and not si.enabled_option_10_2 and
            not si.enabled_option_10_3):
        si.enabled_option_10 = True

    # FCS
    if not si.enabled_option_14_1 and not si.enabled_option_14_2:
        si.enabled_option_14 = True

    # transparency
    if (not si.enabled_option_15_1 and not si.enabled_option_15_2 and
            not si.enabled_option_15_3):
        si.enabled_option_15 = True

    _verify_frame_format(si)

    if si.enabled_option_16 and si.enabled_option_24:
        msg = (f"Seven-bit data path transparency cannot "
               f"be used with Option 24 - no bit or octet insertion")
        # print(msg, file=sys.stderr)
        if logger:
            logger.error(msg)
        raise AssertionError(msg)

    _verify_allowed_options(si)
    return


def _verify_allowed_options(si):
    allowed = SystemInformation.ALLOWED_OPTIONS[si.hdlc_class_name]
    for opt_list in si.options:
        for opt in opt_list:
            if opt not in allowed:
                msg = (f"Option {opt} not allowed in "
                       f"{si.hdlc_class_name}")
                print(msg, file=sys.stderr)
                raise AssertionError(msg)
    return


def _verify_class_of_procedures(si, index):
    default_cop = si.class_of_procedures[index]
    si.hdlc_class_name = default_cop[0]
    si.designation = si.hdlc_class_name
    si.station_role = default_cop[1]
    si.data_communication = default_cop[2]

    if si.hdlc_class_name not in [class_designations.UNC,
                                    class_designations.UAC,
                                    class_designations.UCC,
                                    class_designations.BAC,
                                    class_designations.BCC]:
        msg = f"Unknown class designation {si.hdlc_class_name}"
        print(msg, file=sys.stderr)
        raise AssertionError(msg)

    if si.station_role not in [data_station_role.PRIMARY,
                                 data_station_role.CONTROL,
                                 data_station_role.SECONDARY,
                                 data_station_role.TRIBUTARY,
                                 data_station_role.COMBINED,
                                 data_station_role.PEER]:
        msg = f"Unknown station role {si.station_role}"
        print(msg, file=sys.stderr)
        raise AssertionError(msg)

    if si.data_communication not in [
        data_communications.TWO_WAY_ALTERNATE,
        data_communications.TWO_WAY_SIMULTANEOUS]:
        msg = f"Unknown data communication {si.data_communication}"
        print(msg, file=sys.stderr)
        raise AssertionError(msg)

    if si.hdlc_class_name == class_designations.UNC:
        si.operational_mode = operational_mode.NRM
        si.disconnected_mode = operational_mode.NDM
        if si.station_role not in [data_station_role.PRIMARY,
                                     data_station_role.SECONDARY]:
            msg = (f"station_role {si.station_role} not "
                   f"valid for Class {class_designations.UNC}")
            print(msg, file=sys.stderr)
            raise AssertionError(msg)
    elif si.hdlc_class_name == class_designations.UAC:
        si.operational_mode = operational_mode.ARM
        si.disconnected_mode = operational_mode.ADM
        if si.station_role not in [data_station_role.PRIMARY,
                                     data_station_role.SECONDARY]:
            msg = (f"station_role {si.station_role} not "
                   f"valid for Class {class_designations.UAC}")
            print(msg, file=sys.stderr)
            raise AssertionError(msg)
    elif si.hdlc_class_name == class_designations.BAC:
        si.operational_mode = operational_mode.ABM
        si.disconnected_mode = operational_mode.ADM
        if si.station_role != data_station_role.COMBINED:
            msg = (f"station_role {si.station_role} not "
                   f"valid for Class {class_designations.BAC}")
            print(msg, file=sys.stderr)
            raise AssertionError(msg)
    elif si.hdlc_class_name == class_designations.UCC:
        si.operational_mode = operational_mode.UCM
        si.disconnected_mode = operational_mode.UCM
        if si.station_role not in [data_station_role.CONTROL,
                                     data_station_role.TRIBUTARY]:
            msg = (f"station_role {si.station_role} not "
                   f"valid for Class {class_designations.UCC}")
            print(msg, file=sys.stderr)
            raise AssertionError(msg)
    elif si.hdlc_class_name == class_designations.BCC:
        si.operational_mode = operational_mode.BCM
        si.disconnected_mode = operational_mode.BCM
        if si.station_role != data_station_role.PEER:
            msg = (f"station_role {si.station_role} not "
                   f"valid for Class {class_designations.BCC}")
            print(msg, file=sys.stderr)
            raise AssertionError(msg)
    return


def _verify_frame_format(si):

    if (si.support_frame_format_only and
            not si.supported_frame_format_types_list):
        msg = (f"System information is configured to support only Frame "
               f"Formats but no frame formats have been specified")
        print(msg, file=sys.stderr)
        raise AssertionError(msg)

    if si.enabled_option_22:
        for ff in si.supported_frame_format_types_list:
            if not (0 <= ff <= 8):
                msg = f"Invalid frame format {ff}, must be 0 to 8"
                print(msg, file=sys.stderr)
                raise AssertionError(msg)

            # verify Frame Format type requirements
            if ff == 1:
                # Annex H.2 - This frame format does not use segmentation
                # and requires disabled bit or octet insertion
                if si.enabled_option_23:
                    msg = (f"Frame format {ff} does not use "
                           f"Option 23 - segmentation")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
                if not si.enabled_option_24:
                    msg = (f"Frame format {ff} "
                           f"requires Option 24 - no bit or octet insertion")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
            elif ff == 2:
                # Annex H.3 - This frame format requires segmentation
                # subfield and HCS
                if not si.enabled_option_23:
                    msg = (f"Frame format {ff} requires Option 23 - "
                           f"segmentation")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
                if not si.enabled_option_26:
                    msg = (f"Frame format {ff} requires Option 26 - "
                           f"header check sequence")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
            elif ff == 3:
                # Annex H.4 - This frame format requires
                # multiple address fields, segmentation subfield and HCS
                if not si.enabled_option_21:
                    msg = (f"Frame format {ff} requires Option 21 - "
                           f"multiple address fields")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
                if not si.enabled_option_23:
                    msg = (f"Frame format {ff} requires Option 23 - "
                           f"segmentation")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)
                if not si.enabled_option_26:
                    msg = (f"Frame format {ff} requires Option 26 - "
                           f"header check sequence")
                    print(msg, file=sys.stderr)
                    raise AssertionError(msg)

    return
