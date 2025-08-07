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
import binascii
import copy
import datetime
import queue
import random
import sys
import threading
import time

from iso13239 import address_field
from iso13239 import class_designations as cd
from iso13239 import command_encodings
from iso13239 import data_communications as dc
from iso13239 import data_station_role as dsr
from iso13239 import hdlc_frame
from iso13239 import operational_mode as om
from iso13239 import supervisory_encodings as se
from iso13239 import system_information
from iso13239.address_field import AddressField
from iso13239.control_field import ControlField
from iso13239.data_link_layer_subfield.address_resolution import AddressResolution
from iso13239.data_link_layer_subfield.data_link_layer_field import (
    DataLinkLayerField)
from iso13239.data_link_layer_subfield.hdlc_parameters_group import HdlcParametersGroup, \
    ClassesOfProcedures, HdlcOptionalFunctions
from iso13239.data_link_layer_subfield.information_field import InformationField
from iso13239.data_link_layer_subfield.mode_and_modulus_group import ModeAndModulusGroup
from iso13239.data_link_layer_subfield.multilink_parameter_group import \
    MultilinkParametersGroup
from iso13239.data_link_layer_subfield.user_data_field import UserDataField
from iso13239.data_link_layer_subfield.user_defined_parameter_group import \
    UserDefinedParametersGroup
from iso13239.frame_reject_information import FrameRejectInformation
from iso13239.selective_reject_field import SelectiveRejectField

# the amount of time the testing_allow_next_* methods wait before raising an
# assertion. This should be more than twice the default Retry Timeout value
TESTING_WAIT_TIME_S = (system_information.SystemInformation
                       .DEFAULT_RETRY_TIMEOUT_MS) * 3.0 / 1000.0


class NetworkLayer(threading.Thread):

    IN_PROGRESS = -8
    PROTOCOL_OPTION_ERROR = -7
    REMOTE_DISCONNECTED = -6
    CONNECTION_FAILED = -5
    MESSAGE_TOO_LONG = -4
    BUFFER_FULL = -3
    SYSTEM_FAILURE = -2
    FAILED = -1
    SUCCESS = 1

    # used to send commands to the run thread
    WRITE = 2
    FLUSH = 3
    UPDATE_SETTINGS = 4

    INCOMING_QUEUE_FULL = "Incoming Queue Full"
    DISCONNECTED = "Disconnected"

    message_id = 0

    def __init__(self, dll, system_info, do_stop, logger, record_filename=""):
        super(NetworkLayer, self).__init__()
        self.dll = dll
        self.si = system_info
        self.do_stop = do_stop
        self.logger = logger
        self.record_filename = record_filename

        # don't repeat the same logger message hundreds of times...
        self._last_logger_message = ""

        # the stations operational mode
        # system starts in Asynchronous Disconnected Mode
        self._operational_mode = None
        self.operational_mode = self.si.disconnected_mode
        self._next_operational_mode = None

        self.all_addresses = ([self.si.address, AddressField.ALL_STATION_INT] +
                              self.si.group_address_list)

        # this must be set to True by higher layer when the station is ready
        # to receive incoming messages
        # self.ready_to_receive = False
        self.receive_not_ready_list = []
        # keep a record of remote ready to receive
        self.remote_ready_to_receive = False
        # set when the remote changed from RNR to RR, so we can re-send
        # queued up messages
        self.remote_ready_to_receive_transitioned = False

        self.running = threading.Event()

        # self._incoming_queue = queue.Queue(maxsize=self.si.window_size_rx)
        self._incoming_list_lock = threading.Lock()
        self._incoming_list = []
        self._outgoing_list_lock = threading.Lock()
        self._outgoing_list = []

        # keep track of the last sent message id, used for blocking writes
        self._last_sent_message_id_lock = threading.Lock()
        self._last_sent_message_id = []
        # keep a record of v_s to message_id, send_result
        self._v_s_message_id = dict()

        # keep track of the write time and resend if there is no ACK
        # key=tx_time, val=(message_id, destination, control, msg)
        self._write_i_frame_timeouts = dict()
        self._write_u_frame_timeouts = dict()
        # record the last incoming message's arrival time
        self._last_arrival_time = None
        self._last_i_frame_ack_count = 0

        # used to perform Time-out recovery
        self._n_s_sequence_error = False
        self._timeout_recovery_in_progress = False
        self._timeout_recovery_probe_sent = False
        self._timeout_recovery_result = None
        self._timeout_poll_bit_expected = None

        self._sent_disc = False

        # used for XID exchange
        if self.si.enabled_option_1:
            self.count_xid_received = 0
            self.count_xid_written = 0
            self._xid_command_sent = False
            self.exchange_identification_callback = None
            self.exchange_identification_response_callback = None
            self.xid_response = None
            self.xid_accepted = None

        # used to perform sequence number recovery using REJ command/response
        if self.si.enabled_option_2:
            self._sent_reject = False
            self._reject_received = False

        # the send state variables
        self.v_s = -1
        self._last_received_n_r = -1

        # the recieve state variables
        self.v_r = 0
        self._stop_i_frames_invalid_n_r = False

        if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2
                or self.si.enabled_option_3_3):
            self._sent_selective_reject = False
            self._sent_selective_reject_time = None
            self._srej_n_r_list = []
            self._srej_sent_n_r_list = []
            self._srej_n_r_sent_since_p_bit = []
            self._reject_received = False
            self._reject_last_n_r = -1
            self._hold_incoming_messages = dict()
            self._last_srej_control = None
            self._last_srej_hold_list = []
            self._last_srej_v_r = -1

        # state variable for the poll/final bit
        self._have_pf_bit = True
        self._have_pf_bit_time = None
        self._have_remote_pf_bit = False
        # this is used to delay sending the poll bit until the following
        # frame after it was received. It is used exclusively to enable some
        # tests to match the examples in Annex B, specifically B.5.2.2,
        # B.5.2.3, B.5.3.2
        self.delay_pf_bit = False
        self._delay_pf_bit = False

        # set if a RSET command is sent, cleared when the UA response is
        # received
        if self.si.enabled_option_11:
            self._sent_reset = False

        # TEST result
        if self.si.enabled_option_12:
            # test_result = result, address, information
            self._test_result = (NetworkLayer.IN_PROGRESS, -1, b"")
            self._test_timeout = None
            self._test_result_lock = threading.Lock()

        # the sequence number modulus
        self.sn_mod = 8
        if self.si.enabled_option_10_1:
            self.sn_mod = 128
        elif self.si.enabled_option_10_2:
            self.sn_mod = 32768
        elif self.si.enabled_option_10_3:
            self.sn_mod = 2147483648
        # used in example B.9.3.7 to prefer SABME over SABM
        self.prefer_extended_sequence_numbers = True
        self.sxxm_command_sent = None
        self.sxxm_command_received = None
        self.sxxm_command_user_parameters = b""
        self.sxxm_command_message = b""
        self.sxxm_command_iff = None

        # used for building frames
        self._frame = hdlc_frame.HdlcFrame(self.si, self.logger)

        # used to notify the station that a request disconnect frame has been
        # received
        if self.si.enabled_option_13:
            self.request_disconnect_callback = None
        # used to pass user data received during data link setup and
        # disconnect back to the calling program
        if self.si.enabled_option_18:
            self.data_link_disconnect_callback = None
        if self.si.enabled_option_19:
            self.data_link_setup_callback = None

        # used to notify station that a request initialization was received
        if self.si.enabled_option_5:
            self.request_initialization_callback = None
            self.count_request_initialization_received = 0
            self.count_request_initialization_written = 0
            self.count_set_initialization_received = 0
            self.count_set_initialization_written = 0

        if self.si.enabled_option_6:
            self.poll_received_callback = None
            self.count_poll_received = 0
            self.count_poll_written = 0

        # counters
        self.count_checkpoint_recovery = 0
        self.count_commands = 0
        self.count_duplicate_sequence_number = 0
        self.count_frmr_received = 0
        self.count_frmr_written = 0
        self.count_incoming = 0
        self.count_outgoing = 0
        self.count_receive_ready_received = 0
        self.count_receive_not_ready_received = 0
        self.count_receive_ready_written = 0
        self.count_receive_not_ready_written = 0
        self.count_i_frame_retransmit_timeouts = 0
        self.count_i_frames_dropped = 0
        self.count_i_frames_no_poll_received = 0
        self.count_i_frames_received = 0
        self.count_i_frames_response_received = 0
        self.count_i_frames_written = 0
        self.count_poll_bit_expected_timeouts = 0
        if self.si.enabled_option_2:
            self.count_reject_received = 0
            self.count_reject_written = 0
        if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                self.si.enabled_option_3_3):
            self.count_selective_reject_received = 0
            self.count_selective_reject_written = 0
        self.count_rset_received = 0
        self.count_rset_written = 0
        self.count_s_frames_received = 0
        self.count_s_frames_written = 0
        self.count_sxxm_commands_received = 0
        self.count_sxxm_commands_written = 0
        self.count_test_received = 0
        self.count_test_written = 0
        self.count_u_frame_retransmit_timeouts = 0
        self.count_u_frames_received = 0
        self.count_u_frames_written = 0
        if self.si.enabled_option_13:
            self.count_request_disconnect_received = 0

        # error counters
        self.error_buffer_full_count = 0
        self.error_build_frame_incorrect_count = 0
        self.error_dropped_i_frame_command_count = 0
        self.error_dropped_i_frame_response_count = 0
        self.error_incoming_queue_full_count = 0
        self.error_max_information_field_length_count = 0
        self.error_message_too_long_count = 0
        self.error_receive_incorrect_sequence_number_count = 0
        self.error_retry_attempts_exceeded_count = 0
        self.error_sequence_number_not_available_count = 0
        self.error_write_failed_count = 0

        self._destination = AddressField.NO_STATION_INT

        self.system_failure = False

        # used to coordinate sending/receiving messages during tests
        self.test_blocked = threading.Event()
        self.test_blocked.clear()
        self.test_enabled = threading.Event()
        self.test_enabled.clear()
        self.test_lock = threading.Lock()
        self.test_incoming_allowed = 0
        self.test_outgoing_allowed = 0

        # set when a checkpoint recovery is needed
        self.checkpoint_recovery = False
        self._checkpoint_n_r = -1
        self._checkpoint_n_s = -1
        # allows recovery of P bit in checkpoint recovery of aborted message
        self._last_transmission = (-1, None, 0, b"", -1, None)
        self._last_f_bit_n_r = -1
        self.f_bit_recovery = False

        # place to store the next outgoing S message, newer S messages 
        # overwrite existing unsent S messages
        self._outgoing_s_message = None
        self._last_outgoing_s_message = None
        self._outgoing_s_message_lock = threading.Lock()
        return

    def _get_address(self):
        return self.si.address

    def _set_address(self, addr):
        self._logger_debug(f"NL {self.si.address}: set new address={addr}")
        self.si.address = addr
        # set the new address places
        self.all_addresses = ([addr, AddressField.ALL_STATION_INT] +
                              self.si.group_address_list)
        # change the starting values also, so they can be reset
        # correctly after the link is reset
        self.si.starting_values.address = addr
        # dll makes a copy of the system information, so need to set
        # its address too
        self.dll.si.address = addr
        self.dll.si.starting_values.address = addr
        return

    address = property(_get_address, _set_address)

    def _get_operational_mode(self):
        return self._operational_mode

    def _set_operational_mode(self, mode):
        self._logger_debug(f"NL {self.si.address}: "
                           f"setting operational mode to {mode}")
        assert mode is not None, "This should never happen"
        self._operational_mode = mode
        return

    operational_mode = property(_get_operational_mode, _set_operational_mode)

    def _get_ready_to_receive(self):
        return len(self.receive_not_ready_list) == 0

    ready_to_receive = property(_get_ready_to_receive)

    def run(self):
        self.dll.blocking = False

        self.running.set()
        self._logger_debug(f"NL {self.si.address}: is running")

        rx_none = [], None, b""
        try:
            while not self.do_stop.is_set():

                # this while self.test_enabled... loop is to block the node
                # from processing in messages until the test script allows
                # it is used for testing only
                self._testing_wait_for_allow()

                # check if any unacknowledged frames need to be retransmitted
                self._check_retransmit_frame_timeouts()

                rx_addr, rx_cntl, rx_info = rx_none
                # read from the inbound message queue if this is not a test,
                # or if it is, if we are allowed another read
                if (not self.test_enabled.is_set() or
                        self.test_incoming_allowed > self.count_incoming):
                    if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2
                            or self.si.enabled_option_3_3):
                        # if using SREJ, check if we can accept the next
                        # stored value, else check for incoming messages
                        try:
                            held_msg = self._hold_incoming_messages[self.v_r]
                            rx_addr, rx_cntl, rx_info = held_msg
                            del self._hold_incoming_messages[self.v_r]
                        except KeyError:
                            rx_addr = []  # no message, fall through to dll.read
                    if not rx_addr:
                        rx_res = self.dll.read(blocking=False)
                        rx_addr, rx_cntl, rx_info, rx_arrival_time = rx_res
                        if rx_addr:
                            self.count_incoming += 1
                            self._last_arrival_time = rx_arrival_time
                else:
                    rx_addr, rx_cntl, rx_info = rx_none

                if rx_addr:
                    # destination address is index 0
                    self._receive_frame(rx_addr[0], rx_cntl, rx_info)

                    if self.si.data_communication == dc.TWO_WAY_ALTERNATE:
                        # if Two-Way Alternate, wait until the message is
                        # received before attempting to send the next
                        # outgoing message
                        time.sleep(0.001)
                        continue

                # if testing, make sure incoming reads happen before outgoing
                # reads otherwise the sequence of messages can be reversed
                if (self.test_enabled.is_set() and
                        self.count_incoming < self.test_incoming_allowed and
                        self.count_commands < self.test_outgoing_allowed):
                    self._logger_debug(f"waiting for next incoming "
                                       f"{self.count_incoming} < "
                                       f"{self.test_incoming_allowed} and "
                                       f"{self.count_commands} < "
                                       f"{self.test_outgoing_allowed}...")
                    time.sleep(0.001)
                    continue

                # get the next outgoing message
                out_info = self._get_next_outgoing_message()

                # if not messages, sleep and try again
                if not out_info and not rx_addr:
                    time.sleep(0.001)
                    continue
                elif not out_info:
                    continue

                msg_id, cntl, dest, msg, tx_attempt, cmd, final = out_info

                if cmd == NetworkLayer.FLUSH:
                    do_flush = msg
                    self.dll.flush(do_flush)
                    self.count_commands += 1
                    continue
                elif cmd == NetworkLayer.UPDATE_SETTINGS:
                    self._logger_debug(f"NL {self.si.address}: "
                                       f"received update settings={msg}")
                    set_to_starting = False
                    if dest < 0:
                        set_to_starting = True
                    self.dll.update_hdlc_parameters(msg, set_to_starting)
                    self._update_hdlc_parameters(msg)
                    self._logger_debug(f"NL {self.si.address}: "
                                       f"updated {self.si}")
                    self.count_commands += 1
                    if final:
                        self._reset_link_state()
                    continue
                elif cmd != NetworkLayer.WRITE:
                    if self.logger:
                        self.logger.error(
                            f"NL {self.si.address}: received unknown command "
                            f"{cmd}")
                    self.count_commands += 1
                    continue
                # else continue on through
                if tx_attempt >= self.si.retransmission_attempts > 0:
                    # if not ACK after N attempts, consider the link down
                    self.error_retry_attempts_exceeded_count += 1
                    self._logger_debug(f"NL {self.si.address}: "
                        f"message_id={msg_id} retry attempts exceeded, "
                        f"{tx_attempt} >= {self.si.retransmission_attempts}")
                    self._reset_link_state()
                    if self.si.operational_mode in [om.ARM, om.ABM]:
                        self.operational_mode = om.ADM
                    else:  # NRM
                        self.operational_mode = om.NDM
                    continue

                if cntl.format == ControlField.I_FORMAT:
                    self._write_i_frame(msg_id, cntl, dest, msg, tx_attempt,
                                        final)
                elif cntl.format == ControlField.U_FORMAT:
                    self._write_u_frame(msg_id, cntl, dest, msg, tx_attempt,
                                        final)
                else:
                    if self.logger:
                        self.logger.error(f"NL {self.si.address}: "
                            f"received write for S message")
        except Exception as ex:
            raise ex
        finally:
            self.running.clear()

        self._logger_debug(f"NL {self.si.address}: is exiting")
        return

    def disconnect_data_link(self, destination, msg=b"", blocking=False):
        """
        6.12.4.1.2 Disconnecting the data link

        Either combined station may disconnect the data link. It shall send
        the DISC command and start a response time-out function. The other
        combined station, in an operational mode, upon receiving a DISC
        command, shall send a UA response and enter the disconnected mode
        (ADM). If the other station is already in disconnected mode, it shall
        send the DM response. The initiating station upon receiving a UA or
        DM response shall stop the time-out function.

        :param destination:
        :param msg:
        :param blocking:
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: disconnect data link ...")

        if self.system_failure:
            self._logger_debug(f"NL {self.si.address}: has system failure")
            return self.SYSTEM_FAILURE

        # if already disconnected, return success
        disconnected_mode = [om.ADM, om.NDM]
        if self.operational_mode in disconnected_mode:
            return self.SUCCESS

        if not self.si.disconnected_mode:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"mode does not support disconnect data link")
            return self.PROTOCOL_OPTION_ERROR

        pf = 1
        res = self._send_disc(destination, pf, msg)
        if res < 0:
            return res

        if blocking:
            while (self.get_data_link_status() not in disconnected_mode and
                   not self.do_stop.is_set()):
                time.sleep(0.01)

        if self.do_stop.is_set():
            return self.FAILED

        return res

    def exchange_identification(self, destination, include_information,
                                user_parameters, user_data, blocking):
        if not self.si.enabled_option_1:
            return NetworkLayer.PROTOCOL_OPTION_ERROR

        if self.system_failure:
            self._logger_debug(f"NL {self.si.address}: has system failure")
            return self.SYSTEM_FAILURE

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        pf = 0
        if (self.si.station_role not in [dsr.PRIMARY, dsr.COMBINED] or
                destination == AddressField.ALL_STATION_INT):
            # 7.3 The primary/combined station transmits an XID command frame
            # with the P bit set to 1
            # 8.2.1 XID command frame sent with the All-Stations address
            # whall have the P-bit set to 1
            pf = 1

        # 7.5 Frame Format negotiation
        # - only applies if the station supports basic mode
        # - Initiating station will start using basic mode
        if (self.operational_mode == self.si.disconnected_mode and
                not self.si.support_frame_format_only):
            # support basic format, disable frame format until commanded to
            # enable it using a set mode command
            self.si.enabled_option_22 = False

        # create the control character
        xid_cntl = ControlField(ControlField.U_FORMAT,
                                command_encodings.XID, pf)

        # create the XID information
        info_bytes = b""
        if include_information:
            info_bytes = self._create_xid_information(self.si.address,
                                                      user_parameters, user_data)

        self._xid_command_sent = True

        self._write_u_frame(message_id, xid_cntl, destination, info_bytes, 0,
                            blocking, pf)

        self.count_xid_written += 1

        return NetworkLayer.SUCCESS

    def flush(self):
        self._logger_debug(f"NL {self.si.address}: flush called ...")

        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        do_flush = threading.Event()

        self._outgoing_list_lock.acquire()
        try:
            in_msg = (message_id, None, 0, do_flush, 0, NetworkLayer.FLUSH,
                      None)
            self._outgoing_list.append(in_msg)
        finally:
            self._outgoing_list_lock.release()

        while not do_flush.is_set() and not self.do_stop.is_set():
            time.sleep(0.001)

        if self.do_stop.is_set():
            self._logger_debug(f"NL {self.si.address}: flush exiting!")
            return False

        self._logger_debug(f"NL {self.si.address}: flush complete")
        return True

    def get_data_link_status(self):
        return self.operational_mode

    def get_test_response(self):
        self._test_result_lock.acquire()
        try:
            res = self._test_result
        finally:
            self._test_result_lock.release()
        return res

    def poll(self, destination, response_required=False, blocking=False):
        """
        6.15.6 Option 6 - UP command

        Provides the ability to perform unnumberd group and all-stations
        polling as well as unnumbered individual polling.

        The UP command frame contains no sequence numbers, acknowledges no
        frames received and is addressable to one or more or all of the
        stations. Data link access negotiation is left up to the
        implementation. Responses are optional if the P bit is set to zero,
        they are mandatory if the P bit is set to 1.

        It is suggested that a specified last station to respond set the F
        bit to the value of the P bit so the sending station does not have to
        rely on a time-out.

        :param destination:
        :param response_required:
        :param blocking:
        :return:
        """
        if not self.si.enabled_option_6:
            return NetworkLayer.PROTOCOL_OPTION_ERROR

        if self.system_failure:
            self._logger_debug(f"NL {self.si.address}: has system failure")
            return self.SYSTEM_FAILURE

        pf = 0
        if response_required:
            pf = 1

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        up_cntl = ControlField(ControlField.U_FORMAT,
                               command_encodings.UP,
                               poll_bit=pf)
        self._write_u_frame(message_id, up_cntl, destination, b"", 0,
                            blocking, pf)

        self.count_poll_written += 1

        return NetworkLayer.SUCCESS

    def read(self, blocking=False):
        return self._read(ControlField.I_FORMAT, blocking)

    def ready(self, ready=True):
        self._logger_debug(f"NL {self.si.address}: ready({ready}) called")

        # can't be ready if not in an operational mode
        if self.operational_mode == om.IM:
            self._logger_debug(f"NL {self.si.address}: "
                               f"ready({ready}) IN_PROGRESS")
            return self.IN_PROGRESS

        if self.operational_mode in [om.ADM, om.NDM]:
            self._logger_debug(f"NL {self.si.address}: ready({ready}) FAILED")
            return self.FAILED

        if not ready:
            sf = se.RNR
        else:
            sf = se.RR
        info = b""
        force_poll_bit = self._have_pf_bit
        self._write_s_frame(sf, self.v_r, info, force_poll_bit)
        self._logger_debug(f"NL {self.si.address}: ready({ready}) SUCCESS")
        return self.SUCCESS

    def recv(self, blocking=False):
        return self._read(ControlField.U_FORMAT, blocking)

    def request_disconnect(self, blocking=False):
        """
        6.15.13 Option 13 - request disconnect

        The request disconnect optional function provides a mechanism for a
        secondary/combined station to request that a data link disconnect be
        initiated by a primary/combined station.

        Upon receipt of the RD response frame, the primary/combined station may:
        a) ignore the RD and continue with normal procedures
        b) accept the RD and issue a DISC command frame

        There is no information in the RD frame

        :param blocking:
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: request disconnect ...")

        if self.system_failure:
            self._logger_debug(f"NL {self.si.address}: has system failure")
            return self.SYSTEM_FAILURE

        # if already disconnected, return success
        disconnected_mode = [om.ADM, om.NDM]
        if self.operational_mode in disconnected_mode:
            return 0

        pf = 1
        res = self._send_rd(pf, blocking)
        return res

    def request_initialization(self):
        if not self.si.enabled_option_5:
            return NetworkLayer.PROTOCOL_OPTION_ERROR

        if self.si.station_role == dsr.PRIMARY:
            if logger:
                logger.error(f"NL {self.si.address}: RIM not supported "
                             f"for PRIMARY")
            return NetworkLayer.ERROR

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        # 5.5.3.4.5 Once a RIM response has been sent, any commands received
        # (other than SIM, DISC, XID or TEST) shall be monitored to
        # retransmit a RIM response.
        # set mode to initialization_mode
        self.operational_mode = om.IM
        self._next_operational_mode = self.si.operational_mode

        self.count_request_initialization_written += 1

        # Create the control character
        rim_cntl = ControlField(ControlField.U_FORMAT,
                               command_encodings.RIM, poll_bit=0)
        res = self._write_u_frame(message_id, rim_cntl, self.si.address, b"",
                                  0, final=0)
        return res

    def setup_data_link(self, destination, message=b"", user_parameters=b"",
                        blocking=False):
        """
        5.5.3.3.3 Set asynchronous  balanced mode (SABM) command

        The SABM command shall be used to place the addressed combined station
        in the asynchronous balanced mode (ABM) where all control fields are
        one octet in length. The combined station shall confirm acceptance of
        the SABM command by transmitting a UA response. Upon acceptance of this
        command the send and receive state variables shall be set to zero.

        An information field may be present in the SABM command.

        6.12.4.1.1 Setting up the data link

        Either combined station may take the initiative to initialize the data
        link. It shall send the SABM command and start a response time-out
        function. The other combined station, upon receiving the SABM command
        shall send a UA response and reset both its send and receive state
        variables to zero. If the UA response is received correctly the data link
        set-up shall be complete and the initiating combined station shall set
        both its state variables to zero, stop the response time-out and enter
        the indicated mode. If, upon receipt of the SABM command, a combined
        station determines that it can not enter the indicated mode, it shall
        send the DM response. If the DM response is received correctly,
        the initiating combined station shall stop the response time-out.

        If a SABM command, UA response or DM response are not received correctly,
        it shall be ignored. The time-out will expire and the originating station
        will resend the SABM command.

        6.12.4.1.4 Simultaneous attempts to set mode (contention)

        When the sent and received mode setting commands are the same,
        each combined station shall send a UA response. Each may enter the
        indicated mode immediately or defer until receiving a UA response. In
        the latter case, if the UA response is not received, the combined
        station may enter the mode when the response time-out expires,
        or the station may reissue the mode setting command.

        When the mode setting commands are different, the station shall enter
        ADM and issue a DM response. In the case of a DISC command,
        no further action is required. In the case of contention between
        SABM and SABME or SM command, the combined station sending the SAMBE
        or SM command shall have priority over the combined station sending
        the SABM command in re-attempting data link establishment.

        :return:
        """
        self._logger_debug(f"NL {self.si.address}: setup data link ...")

        if self.system_failure:
            self._logger_debug(f"NL {self.si.address}: "
                               f"returning system failure")
            return self.SYSTEM_FAILURE

        if self.si.operational_mode not in [om.NRM, om.ARM, om.ABM]:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                                  f"mode does not support setup data link")
            return self.PROTOCOL_OPTION_ERROR

        # record the destination
        self._destination = destination
        # set mode to initialization_mode early to avoid race conditions with
        # subsequent calls to ready() set
        self.operational_mode = om.IM

        pf = 1
        res = self._send_sxxm(self.si.operational_mode, destination, pf,
                              user_parameters, message)
        if res < 0:
            return res

        if blocking:
            while (self.get_data_link_status() == om.IM and
                   not self.do_stop.is_set()):
                time.sleep(0.01)
            # check the link was established
            if self.get_data_link_status() in [om.IM, om.NDM, om.ADM]:
                res = self.FAILED

        if self.do_stop.is_set():
            res = self.FAILED

        self._logger_debug(f"NL {self.si.address}: "
                           f"setup data link returning {res}")
        return res

    def test(self, destination, information=b"", pf=0):
        if not self.si.enabled_option_12:
            return NetworkLayer.PROTOCOL_OPTION_ERROR

        # calculate the timeout time
        to_time = (datetime.datetime.now() +
                   datetime.timedelta(seconds=self.si.ack_timer_ms*1000))

        # send a test message, reset the previous test information
        res = (NetworkLayer.IN_PROGRESS, -1, b"")
        self._test_result_lock.acquire()
        try:
            self._test_result = res
            self._test_timeout = to_time
        finally:
            self._test_result_lock.release()

        self.count_test_written += 1

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        test_cntl = ControlField(ControlField.U_FORMAT,
                                 command_encodings.TEST,
                                 poll_bit=pf)
        self._write_u_frame(message_id, test_cntl, destination, information,
                            0, final=pf)
        return res

    def testing_allow_next_incoming(self):
        _time_except = (datetime.datetime.now() +
                        datetime.timedelta(seconds=TESTING_WAIT_TIME_S))
        # wait until the dll has received the next incoming frame
        while self.dll.count_frames_received < self.test_incoming_allowed:
            assert datetime.datetime.now() < _time_except, "incoming hung 1"
            time.sleep(0.001)
        self.test_lock.acquire()
        self.test_incoming_allowed += 1
        self.test_lock.release()
        # wait until the network layer has read the next incoming frame
        while (self.count_incoming < self.test_incoming_allowed or
                (self.count_incoming == self.test_incoming_allowed and
                 not self.test_blocked.is_set())):
            assert datetime.datetime.now() < _time_except, "incoming hung 2"
            time.sleep(0.001)
        return

    def testing_allow_next_outgoing(self):
        _time_except = (datetime.datetime.now() +
                        datetime.timedelta(seconds=TESTING_WAIT_TIME_S))
        # wait for the higher layer to write the next outgoing message
        while self.count_commands < self.test_outgoing_allowed:
            assert datetime.datetime.now() < _time_except, "outgoing hung 1"
            time.sleep(0.001)
        self.test_lock.acquire()
        self.test_outgoing_allowed += 1
        self.test_lock.release()
        # wait for the network layer to read the next outgoing message
        while self.count_commands < self.test_outgoing_allowed:
            assert datetime.datetime.now() < _time_except, "outgoing hung 2"
            time.sleep(0.001)
        return

    def testing_initialize_variables(self):
        # initialize with the current counts
        self.test_enabled.set()
        self.test_lock.acquire()
        while not self.test_blocked.is_set():
            time.sleep(0.001)
        self.test_incoming_allowed = self.count_incoming
        self.test_outgoing_allowed = self.count_commands
        self.test_lock.release()

    def write(self, control, destination, msg, blocking=False, final=None):
        """
        6.12.4.2.1 Sending I frames

        N_S set to the value of the send state variable v_s and with N_R set
        to the value of the recieve state variable v_r. The maximum length of
        the information field in I frames shall be system-defined parameter

        If the combined station is ready to send an I frame with sequence
        number N_S where N_S is equal to the last received ack plus the
        modulo - 1, the combined station shall not send the I frame but shall
        follow the procedure in 6.12.4.3

        The decision to send an I frame as a command or a response, i.e.,
        to use the remote or local address to indicate a P or F bit,
        respectively, shall depend on the need to acknowledge a received P
        bit set to 1 by transmitting a response with the F bit set to 1.

        :param control:
        :param destination: address of the destination station
        :param msg: the byte array to write
        :param blocking:
        :param final: True or False to force P-bit value, None automates
        :return: length of the message, or -1 unknown
        """
        if self.system_failure:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: write called during "
                                  f"System Failure")
            return self.SYSTEM_FAILURE

        if 0 < self.si.maximum_information_field_len_tx < len(msg):
            if self.logger:
                self.logger.error(f"NL {self.si.address}: write message too long")
            self.error_message_too_long_count += 1
            return self.MESSAGE_TOO_LONG

        if self.si.enabled_option_9 and destination not in self.all_addresses:
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: Option 9 does not allow I frame "
                    f"commands, dropping outgoing I frame")
            self.error_dropped_i_frame_command_count += 1
            return self.PROTOCOL_OPTION_ERROR

        # verify this is a legal write for the HDLC class type
        if control.format == ControlField.U_FORMAT:
            if control.modifier == command_encodings.UI:
                if self.si.hdlc_class_name == cd.BCC:
                    # BCC can send only UI commands, not responses
                    if (destination == self.address and
                            not self.si.enabled_option_4):
                        if self.logger:
                            self.logger.error(
                                f"NL {self.si.address}: Class BCC does not allow "
                                f"UI responses, dropping outgoing UI response "
                                f"frame")
                        return self.PROTOCOL_OPTION_ERROR
                elif self.si.hdlc_class_name == cd.UCC:
                    # okay, UCC allows both UI commands and responses
                    pass
                elif not self.si.enabled_option_4:
                    if self.logger:
                        self.logger.error(
                            f"NL {self.si.address}: Class type does not allow "
                            f"UI frames without Option 4, dropping outgoing UI "
                            f"frame")
                    return self.PROTOCOL_OPTION_ERROR

        return self._write(control, destination, msg, blocking, final)

    def _abort_last_message(self, reason="Unknown"):
        message_id, cntl, addr, msg, tx_attempt, final = self._last_transmission
        if self.logger:
            self.logger.error(f"NL {self.si.address}: {reason}")
        if self.dll.abort_message():
            # when aborting a message, check if it contained a
            # P/F bit, if it does, we still have it
            if cntl and cntl.poll_bit:
                if addr == self.si.address:
                    self._logger_debug(f"NL {self.si.address}: "
                        f"aborting {addr},{cntl.sstr(True)}, returning F bit")
                    self._have_remote_pf_bit = True
                else:
                    self._logger_debug(f"NL {self.si.address}: "
                        f"aborting {addr},{cntl.sstr(False)}, returning P bit")
                    self._have_pf_bit = True
                    self._have_pf_bit_time = None
            # return True

        if cntl and cntl.format == ControlField.S_FORMAT:
            # clear this because the last one sent was aborted
            self._last_outgoing_s_message = None

        if (self.si.enabled_option_3_1 and
                self.si.class_of_procedures[0][0] != cd.UAC):
            # if useing SREJ, put the aborted frame back in the front of the
            # outgoing message line
            self._insert_outgoing_message_at_front(message_id, cntl, addr,
                                                   msg, tx_attempt+1, final)

        if self.logger:
            self.logger.debug(f"NL {self.si.address}: {reason} - abort "
                              f"failed")
        return False

    def _check_if_rejected_frame_had_pf_bit(self, rx_control):
        addr = None
        rej_msg = None
        for kk in list(self._write_i_frame_timeouts.keys()):
            prev_i_frame = self._write_i_frame_timeouts[kk]
            _, _, addr, p_cntl, _, _ = prev_i_frame
            if (p_cntl.send_sequence_number ==
                    rx_control.receive_sequence_number):
                rej_msg = p_cntl
                break
        if not rej_msg:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: rejected N(R)="
                    f"{rx_control.receive_sequence_number} not found in "
                    f"_write_i_frame_timeouts")

        if rej_msg and rej_msg.poll_bit:
            if addr != self.si.address:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: Set Poll bit - "
                                      f"rejected frame had P bit")
                self._have_pf_bit = True
                self._have_pf_bit_time = None
        return

    def _check_retransmit_frame_timeouts(self):
        tx_attempt = self._last_transmission[4]
        if tx_attempt >= self.si.retransmission_attempts > 0:
            # if not ACK after N attempts, consider the link down
            self.error_retry_attempts_exceeded_count += 1
            self._logger_debug(f"NL {self.si.address}: "
                f"retry attempts exceeded, "
                f"{tx_attempt} >= {self.si.retransmission_attempts}")
            self._reset_link_state()
            if self.si.operational_mode in [om.ARM, om.ABM]:
                self.operational_mode = om.ADM
            else:  # NRM
                self.operational_mode = om.NDM
            return

        now = datetime.datetime.now()

        if self.si.enabled_option_12:
            # TEST frames are not retransmitted when timeout occurs
            if self._test_timeout and now > self._test_timeout:
                self._test_result_lock.acquire()
                try:
                    self._test_timeout = None
                    self._test_result = (NetworkLayer.FAILED, -1, b"")
                finally:
                    self._test_result_lock.release()

        if self._have_pf_bit_time:  # and self._n_s_sequence_error:
            # check if we lost the P bit, take it back after time-out
            to_time = self._have_pf_bit_time + datetime.timedelta(
                seconds=self.si.ack_timer_ms/1000.0)
            if now > to_time:
                self.count_poll_bit_expected_timeouts += 1
                self._have_pf_bit = True
                self._have_pf_bit_time = None
                self._logger_debug(f"NL {self.si.address}: "
                    f"Set Poll bit - poll bit timeout, taking back P-bit, "
                    f"count_poll_bit_expected_timeouts")
                if not self._outgoing_list_contains_i_frame():
                    # i frame time-out recovery procedure starting
                    self._timeout_recovery_in_progress = True
                    self._timeout_recovery_probe_sent = False
                    self._timeout_recovery_result = None
                    if self.si.hdlc_class_name == cd.UAC:
                        self._timeout_recovery_probe_sent = True
                        self._timeout_recovery_result = True

        if not self.remote_ready_to_receive:
            # if remote not ready only check u frames
            all_times = list(self._write_u_frame_timeouts.keys())
        else:
            all_times = (list(self._write_i_frame_timeouts.keys()) +
                         list(self._write_u_frame_timeouts.keys()))

        retransmit_list = []
        final_already_set = False

        all_times = sorted(all_times)
        for kk in all_times:
            if kk in self._write_i_frame_timeouts.keys():
                to_dict = self._write_i_frame_timeouts
            elif kk in self._write_u_frame_timeouts.keys():
                to_dict = self._write_u_frame_timeouts
            else:
                raise Exception("Impossible!")

            # check for retransmit based upon timeout
            do_retransmit = False
            if not self.checkpoint_recovery and kk < now:
                _tmp = to_dict[kk]
                _, message_id, destination, control, _, final = _tmp

                is_response = False
                if destination in self.all_addresses:
                    is_response = True

                if control.format == ControlField.U_FORMAT:
                    # if it is a u frame, retransmit the message immediately
                    self.count_u_frame_retransmit_timeouts += 1
                    # when the time expires, retransmit u frames
                    do_retransmit = True
                    self._logger_debug(f"NL {self.si.address}: "
                        f"timeout caused by u frame message_id={message_id}, "
                        f"{destination},{control.to_string(is_response)}")
                elif (control.format == ControlField.I_FORMAT and
                        not self._timeout_recovery_in_progress and
                      ((self.si.operational_mode == om.NRM and
                         self.si.station_role == dsr.PRIMARY) or
                       self.si.operational_mode in [om.ARM, om.ABM])):
                    do_timeout = False
                    # if using SREJ, timeout when the remote stops responding
                    if (self.si.enabled_option_3_1 or
                            self.si.enabled_option_3_2 or
                            self.si.enabled_option_3_3):
                        if self._last_arrival_time:
                            to_time = self._last_arrival_time + datetime.timedelta(
                                seconds=self.si.ack_timer_ms / 1000.0)
                            if now > to_time:
                                do_timeout = True
                    else:
                        do_timeout = True

                    if do_timeout:
                        # if it is an i frame, perform the probe time-out
                        # recovery procedure, ex. B.9.2.4 and B.9.2.5
                        # SECONDARY stations do not do timeout recoveries
                        self.count_i_frame_retransmit_timeouts += 1
                        self._logger_debug(f"NL {self.si.address}: "
                            f"timeout caused by i frame message_id="
                            f"{message_id}, {destination},"
                            f"{control.to_string(is_response)}")
                        # i frame time-out recovery procedure starting
                        self._timeout_recovery_in_progress = True
                        self._timeout_recovery_probe_sent = False
                        self._timeout_recovery_result = None
                        if self.si.hdlc_class_name == cd.UAC:
                            self._timeout_recovery_probe_sent = True
                            self._timeout_recovery_result = True

            # retransmit based upon REJ
            if self.si.enabled_option_2 and self._reject_received:
                do_retransmit = True
                self._logger_debug(f"NL {self.si.address}: "
                                   f"retransmit caused by REJ received")

            # retransmit based upon Timeout Recovery procedure success
            if self._timeout_recovery_result:
                do_retransmit = True
                self._logger_debug(f"NL {self.si.address}: "
                    f"retransmit caused by timeout_recovery_result")

            # retransmit based upon remote transitioned to RR
            if self.remote_ready_to_receive_transitioned:
                do_retransmit = True
                self._logger_debug(f"NL {self.si.address}: "
                    f"retransmit caused by remote_ready_to_receive_transitioned")

            # retransmit based upon Checkpoint Recovery
            if self.checkpoint_recovery:
                do_retransmit = True
                self._logger_debug(f"NL {self.si.address}: "
                    f"retransmit caused by checkpoint_recovery")

            # retransmit based upon F-bit Recovery
            if (self.si.hdlc_class_name == cd.UAC and
                    self.si.station_role == dsr.SECONDARY):
                if self.f_bit_recovery:
                    do_retransmit = True
                    self._logger_debug(f"NL {self.si.address}: "
                        f"retransmit caused by F-bit received with same N(R) "
                        f"as previous F-bit")

            # retransmit based upon Poll bit timeout
            if self._timeout_poll_bit_expected:
                if now > self._timeout_poll_bit_expected:
                    do_retransmit = True
                    self.count_poll_bit_expected_timeouts += 1
                    self._timeout_poll_bit_expected = None
                    self._logger_debug(f"NL {self.si.address}: "
                        f"retransmit caused by count_poll_bit_expected_timeouts")

            if do_retransmit:
                _tmp = to_dict[kk]
                (tx_attempt, message_id, destination, control, msg_bytes,
                 final) = _tmp
                del to_dict[kk]

                if self.si.data_communication == dc.TWO_WAY_SIMULTANEOUS:
                    if final:
                        self._logger_debug(f"NL {self.si.address}:   has final")
                        if final_already_set:
                            final = False
                            self._logger_debug(f"NL {self.si.address}:   final already set")
                        elif not self._have_pf_bit:
                            self._have_pf_bit = True
                            self._have_pf_bit_time = None
                            if self._outgoing_list_contains_final_i_frame():
                                final = False
                            self._logger_debug(f"NL {self.si.address}: "
                                f"Set Poll bit - taking back Poll bit")
                    elif (self._have_pf_bit and not final_already_set and
                          not self._outgoing_list_contains_final_i_frame()):
                        # not final, but we have the P bit
                        if (self.si.class_of_procedures[0][0] == cd.UAC and
                                self.si.class_of_procedures[0][1] == dsr.PRIMARY):
                            final = True
                            final_already_set = True
                            # self._have_pf_bit = False
                            # self._have_pf_bit_time = now
                            self._logger_debug(f"NL {self.si.address}: "
                                f"Set Poll bit - setting P-bit on first "
                                f"retransmitted frame")

                # if we are retransmitting an i frame and there is an outgoing
                # RR queued up, remove it, let the i frame perform the ACK
                # take back its P/F bit
                if (control.format == ControlField.I_FORMAT and
                        self._outgoing_s_message):
                    dst, ctl, _, _ = self._outgoing_s_message
                    if ctl.supervisor_function == se.RR:
                        if ctl.poll_bit:
                            if dst in self.all_addresses:
                                self._have_remote_pf_bit = True
                            else:
                                self._logger_debug(f"NL {self.si.address}: "
                                    f"Set Poll bit - taking back Poll bit due "
                                    f"to outgoing S message")
                                self._have_pf_bit = True
                                self._have_pf_bit_time = None
                        self._outgoing_s_message = None
                # if retransmitting an i frame with the P bit set, check if
                # there are any queued up i frame to transmit, if there are,
                # remove it from this one
                if (control.format == ControlField.I_FORMAT and
                        control.poll_bit == 1 and
                        self._outgoing_list_contains_i_frame()):
                    control.poll_bit = 0
                    final = False
                    self._logger_debug(f"NL {self.si.address}: "
                        f"removing P bit from frame {message_id}")

                retransmit_list.append((message_id, control, destination,
                         msg_bytes, tx_attempt+1, NetworkLayer.WRITE, final))
                if self.logger:
                    f_str = ""
                    if final:
                        f_str = ", final"
                    self._logger_debug(f"NL {self.si.address}: "
                        f"re-try {tx_attempt+1} message_id={message_id}, "
                        f"{control.to_string()}{f_str}")

        if (self._timeout_recovery_in_progress and not
                self._timeout_recovery_probe_sent):
            self._abort_last_message("Timeout Recovery")
            self._timeout_recovery_probe_sent = True
            self._logger_debug(f"NL {self.si.address}: "
                f"Set poll bit - S frame force return of P-bit")
            self._have_pf_bit = True
            self._have_pf_bit_time = None
            self._write_s_frame(se.RR, self.v_r,
                                force_poll_bit=True)
            self._send_s_message_waiting()

        if self._timeout_recovery_result:
            self._timeout_recovery_result = None
            self._timeout_recovery_in_progress = False

        if retransmit_list:
            # insert the re-transmitted message in the front of the
            # outgoing list
            self._outgoing_list_lock.acquire()
            self._outgoing_list = retransmit_list + self._outgoing_list
            self._outgoing_list_lock.release()

        if self.remote_ready_to_receive_transitioned:
            self.remote_ready_to_receive_transitioned = False

        if self.checkpoint_recovery:
            self.checkpoint_recovery = False
            self._have_pf_bit = True

        if (self.si.hdlc_class_name == cd.UAC and
                self.si.station_role == dsr.SECONDARY):
            if self.f_bit_recovery:
                self.f_bit_recovery = False

        if self.si.enabled_option_2 and self._reject_received:
            self._reject_received = False
            self._logger_debug(f"NL {self.si.address}: "
                               f"crft: _reject_received=False")
        return

    def _check_srej_retransmit_frame_timeouts(self, rx_control, rx_message):
        self._logger_debug(f"NL {self.si.address}: "
            f"_check_srej_retransmit_frame_timeouts called")
        if not ((self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                 self.si.enabled_option_3_3) and self._reject_received):
            self._logger_debug(f"NL {self.si.address}: "
                f"_check_srej_retransmit_frame_timeouts returned")
            return

        if not self.remote_ready_to_receive:
            # if remote not ready only check u frames
            all_times = list(self._write_u_frame_timeouts.keys())
        else:
            all_times = (list(self._write_i_frame_timeouts.keys()) +
                         list(self._write_u_frame_timeouts.keys()))

        retrans_v_r = [rx_control.receive_sequence_number]
        if rx_message:
            srf = SelectiveRejectField(self.si)
            srf.from_bytes(rx_message)
            retrans_v_r += srf.n_r_list
        self._srej_n_r_list = retrans_v_r

        retransmit_list = []

        all_times = sorted(all_times)
        for kk in all_times:
            if kk in self._write_i_frame_timeouts.keys():
                to_dict = self._write_i_frame_timeouts
            elif kk in self._write_u_frame_timeouts.keys():
                to_dict = self._write_u_frame_timeouts
            else:
                raise Exception("Impossible!")

            _tmp = to_dict[kk]
            tx_attempt, message_id, destination, control, msg_bytes, final = (
                _tmp)

            if control.send_sequence_number in retrans_v_r:

                if final:
                    self._logger_debug(f"NL {self.si.address}:   has final")
                    if not self._have_pf_bit:
                        self._have_pf_bit = True
                        self._have_pf_bit_time = None
                        self._logger_debug(f"NL {self.si.address}: "
                            f"Set Poll bit - taking back Poll bit")
                elif (self._have_pf_bit and
                      not self._outgoing_list_contains_final_i_frame()):
                    # not final, but we have the P bit
                    if (self.si.class_of_procedures[0][0] == cd.UAC and
                            self.si.class_of_procedures[0][1] == dsr.PRIMARY):
                        final = True
                        self._logger_debug(f"NL {self.si.address}: "
                            f"Set Poll bit - setting P-bit on first "
                            f"retransmitted frame")

                # if we are retransmitting an i frame and there is an outgoing
                # RR queued up, remove it, let the i frame perform the ACK
                # take back its P/F bit
                if (control.format == ControlField.I_FORMAT and
                        self._outgoing_s_message):
                    dst, ctl, _, _ = self._outgoing_s_message
                    if ctl.supervisor_function == se.RR:
                        if ctl.poll_bit:
                            if dst in self.all_addresses:
                                self._have_remote_pf_bit = True
                            else:
                                self._logger_debug(f"NL {self.si.address}: "
                                    f"Set Poll bit - taking back Poll bit due "
                                    f"to SREJ retransmit")
                                self._have_pf_bit = True
                                self._have_pf_bit_time = None
                        self._outgoing_s_message = None

                retransmit_list.append((message_id, control, destination,
                         msg_bytes, tx_attempt+1, NetworkLayer.WRITE, final))
                del to_dict[kk]
                if self.logger:
                    f_str = ""
                    if final:
                        f_str = ", final"
                    self._logger_debug(f"NL {self.si.address}: "
                        f"timeout re-try (srej) {tx_attempt+1} frame"
                        f" {message_id}{f_str}")
            elif self._timeout_recovery_result:
                # just completed a timeout recovery and received the SREJ
                # response, reset the timeouts on the remaining messages
                new_kk = kk + datetime.timedelta(seconds=self.si.ack_timer_ms / 1000.0)
                to_dict[new_kk] = _tmp
                del to_dict[kk]

        if self._timeout_recovery_result:
            self._timeout_recovery_result = None
            self._timeout_recovery_in_progress = False

        if retransmit_list:
            # insert the re-transmitted message in the front of the
            # outgoing list
            self._logger_debug(f"NL {self.si.address}: "
                               f"cjrft: update outgoing_list")
            self._outgoing_list_lock.acquire()
            self._outgoing_list = retransmit_list + self._outgoing_list
            self._logger_debug(f"NL {self.si.address}: "
                f"cjrft: outgoing_list length={len(self._outgoing_list)}")
            self._outgoing_list_lock.release()

        if (self.si.enabled_option_3_1 and self._reject_received and
                self._reject_last_n_r != rx_control.receive_sequence_number):
            self._reject_received = False
            self._logger_debug(f"NL {self.si.address}: "
                               f"cjrft: _reject_received=False")

        self._logger_debug(f"NL {self.si.address}: "
                           f"_check_srej_retransmit_frame_timeouts returned")
        return

    def _check_sequence_numbers(self, rx_control):
        res = True

        if rx_control.send_sequence_number != self.v_r:
            # their send_sequence_number is not our N(R)
            if self.logger:
                self.logger.error(f"NL {self.si.address}: received incorrect "
                    f"N(S) sequence number {rx_control.send_sequence_number}, "
                    f"expected {self.v_r}")
            self.error_receive_incorrect_sequence_number_count += 1
            self._n_s_sequence_error = True
            res = False
        else:
            self._n_s_sequence_error = False

        if self.si.enabled_option_2 and res:
            # this is the correct i frame, clear sent_reject
            if self._sent_reject:
                self._logger_debug(f"NL {self.si.address}: Reject complete")
            self._sent_reject = False

        if self.si.enabled_option_3_1 and self._sent_selective_reject and res:
            self._sent_selective_reject_time = None
            self._sent_selective_reject = False

        return res

    def _create_hdlc_parameters(self, system_info):
        # creating the HdlcParametersGroup
        cop_list = []
        for copsi in system_info.class_of_procedures:
            (designation, role, comms) = copsi
            cop = ClassesOfProcedures(designation, role, comms)
            cop_list.append(cop)

        disconnected = False
        if self.operational_mode == system_info.disconnected_mode:
            disconnected = True

        hof_list = []
        for hofsi in system_info.options:
            hof = HdlcOptionalFunctions(hofsi, disconnected)
            hof_list.append(hof)

        hdlcp = HdlcParametersGroup(system_info,
            class_of_procedures_list=cop_list,
            hdlc_optional_functions_list=hof_list,
            operational_mode=self.operational_mode,
                                    )
        return hdlcp

    def _create_optional_information_subfields(self,
            address_resolution_flag=False, hdlc_parameters_flag=False,
            mode_and_modulus_flag=False, multilink_flag=False,
            user_parameters=b"", msg=b""):

        unique_identifier = self.si.unique_identifier

        # creating the AddressResolution
        dll1 = None
        if address_resolution_flag:
            dll1 = DataLinkLayerField(self.si,
                                      AddressResolution.GROUP_IDENTIFIER,
                                      AddressResolution(unique_identifier,
                                                        source_address))

        dll2 = None
        if hdlc_parameters_flag:
            hdlcp = self._get_negotiated_hdlc_parameters()
            if not hdlcp:
                # creating the HdlcParametersGroup
                cop = ClassesOfProcedures(self.si.hdlc_class_name,
                                          self.si.station_role,
                                          self.si.data_communication)
                hof = HdlcOptionalFunctions(self.si.options[0])

                hdlcp = HdlcParametersGroup(self.si,
                    class_of_procedures_list=[cop],
                    hdlc_optional_functions_list=[hof],
                                            )
            dll2 = DataLinkLayerField(self.si,
                                      HdlcParametersGroup.GROUP_IDENTIFIER,
                                      hdlcp)

        dll3 = None
        if mode_and_modulus_flag:
            # creating the ModeAndModulusGroup
            mmp = ModeAndModulusGroup(self.si.data_communication,
                                      self.si.operational_mode,
                                      ControlField.modulo_size)
            dll3 = DataLinkLayerField(self.si,
                                      ModeAndModulusGroup.GROUP_IDENTIFIER, mmp)

        dll4 = None
        if multilink_flag:
            # create the MultilinkParametersGroup
            mlp = MultilinkParametersGroup()
            dll4 = DataLinkLayerField(self.si,
                                      MultilinkParametersGroup.GROUP_IDENTIFIER,
                                      mlp)

        dll5 = None
        if user_parameters:
            # put user_data into a UserDefinedParametersGroup
            udp = UserDefinedParametersGroup(user_parameters)
            dll5 = DataLinkLayerField(self.si,
                UserDefinedParametersGroup.GROUP_IDENTIFIER, udp)

        info = InformationField(self.si, [dll1, dll2, dll3, dll4, dll5],
                                InformationField.GENERAL_PURPOSE_XID_FI, msg)

        return info

    def _create_record_message(self, destination, control="", frame="", is_response=False):
        line = [f"{self.si.address} ->"]
        if control:
            if self.si.station_role in [dsr.COMBINED, dsr.PEER]:
                line.append(f"{destination},{control.sstr(is_response)}")
            else:
                line.append(f"{control.sstr(is_response, include_pf=True)}")
        else:
            line.append("")
        if len(frame) > 80:
            line.append(f"{binascii.hexlify(frame[:18]).decode()}..."
                        f"{binascii.hexlify(frame[-19:]).decode()} ("
                        f"{len(frame)} bytes)")
        else:
            line.append(binascii.hexlify(frame).decode()[:80])
        record = "\t".join(line)
        return record

    def _create_xid_information(self, source_address,
                                user_parameters=None, user_data=None,
                                include_hdlc_parameters=True):
        if not self.si.enabled_option_1:
            return b""

        unique_identifier = self.si.unique_identifier

        # Table 9 - Allowable subfields/groups in optional information field...
        # page 40:
        # XID command/responses subfields:
        #   Format Identifier
        #   Data Link Layer
        #     AddressResolution
        #     HDLC Parameters
        #     Multilink Parameters
        #     User-defined Parameters
        #  User Data

        # creating the AddressResolution
        dll1 = DataLinkLayerField(self.si,
                                  AddressResolution.GROUP_IDENTIFIER,
                                  AddressResolution(unique_identifier,
                                                    source_address))

        dll2 = None
        if include_hdlc_parameters:
            # creating the HdlcParametersGroup
            hdlcp = self._create_hdlc_parameters(self.si)
            dll2 = DataLinkLayerField(self.si,
                                      HdlcParametersGroup.GROUP_IDENTIFIER, hdlcp)

        # create the MultilinkParametersGroup
        mlp = MultilinkParametersGroup()
        dll3 = DataLinkLayerField(self.si,
                                  MultilinkParametersGroup.GROUP_IDENTIFIER,
                                  mlp)

        # put user_data into a UserDefinedParametersGroup
        udp = UserDefinedParametersGroup(user_parameters)
        dll4 = DataLinkLayerField(self.si,
                                  UserDefinedParametersGroup.GROUP_IDENTIFIER,
                                  udp)

        info = InformationField(self.si, [dll1, dll2, dll3, dll4],
                                InformationField.GENERAL_PURPOSE_XID_FI,
                                user_data)
        info_bytes = info.to_bytes()

        return info_bytes

    def _get_mode_setting_commands(self):
        mode_setting_commands = []
        if (self.si.enabled_option_17 or self.si.enabled_option_10_2 or
                self.si.enabled_option_10_3):
            mode_setting_commands.append(command_encodings.SM)

        for hdlc_class_name, _, _ in self.si.class_of_procedures:
            # always support basic mode setting commands
            if hdlc_class_name == cd.UNC:
                mode_setting_commands.append(command_encodings.SNRM)
                if self.si.enabled_option_10_1:
                    mode_setting_commands.append(command_encodings.SNRME)
            elif hdlc_class_name == cd.UAC:
                mode_setting_commands.append(command_encodings.SARM)
                if self.si.enabled_option_10_1:
                    mode_setting_commands.append(command_encodings.SARME)
            elif hdlc_class_name == cd.BAC:
                mode_setting_commands.append(command_encodings.SABM)
                if self.si.enabled_option_10_1:
                    mode_setting_commands.append(command_encodings.SABME)

        return mode_setting_commands

    def _get_negotiated_hdlc_parameters(self):
        if not self.si.enabled_option_1:
            return None

        xid = self.xid_accepted
        if not xid:
            xid = self.xid_response
        if not xid:
            return None

        hdlcp = xid.get_hdlc_parameters()
        return hdlcp

    def _get_next_outgoing_message(self):
        # read from the outbound message queue if this is not a test,
        # or if it is, if we are allowed another outgoing read (after
        # all incoming reads)
        if (self.test_enabled.is_set() and
                self.test_outgoing_allowed <= self.count_commands):
            return None

        # Two-Way Alternate, do not begin sending if we are receiving a message
        if self.si.data_communication == dc.TWO_WAY_ALTERNATE:
            if self.dll.busy_reading():
                return None

        # don't get the next outbound message if the DLL is
        # busy writing the previous outbound message
        if self.dll.send_list_size() > 0 or self.dll.busy_writing.is_set():
            return None

        # if in Initialization or Disconnected Mode, do not send an old S
        # message. This can occur if an incoming message is processed while
        # sending a SXXM command
        if (self._outgoing_s_message and
                self.operational_mode in [om.ADM, om.IM, om.NDM]):
            self._outgoing_s_message = None

        # if an S frame ready to send, send that first.
        # They aren't put in the outgoing message queue
        # because there should only be one S frame queued up
        # at a time, sending the most recent
        if self._outgoing_s_message:
            # send immediately if the S frame is not an RR
            dst, ctl, _, _ = self._outgoing_s_message
            if ctl.supervisor_function != se.RR:
                # send any non-RR s frame immediately.
                self._logger_debug(f"NL {self.si.address}: ack based on not RR")
                self._send_s_message_waiting()
                return None
            do_send_ack = False
            # else, the s message is RR. Check if it needs to be sent
            # immediately or if it should wait to see if it can be replaced
            # by an i frame

            if self.si.ack_every_n_frames > 0:
                # if the system is setup to send a RR for every N i frames
                # received, test for it here. If ack_every_n_frames is zero
                # (default) it acks when appropriate.
                _c = self._last_i_frame_ack_count + self.si.ack_every_n_frames
                if _c <= self.count_i_frames_received:
                    do_send_ack = True
                    self._logger_debug(f"NL {self.si.address}: do_send_ack")

            if (self.si.hdlc_class_name == cd.UNC and
                    self.si.station_role == dsr.SECONDARY and
                    ctl.poll_bit and dst == self.si.address and
                    self._outgoing_list_contains_i_frame()):
                # if we have the F bit and an S frame waiting to
                # return it AND we now have i frames waiting to send,
                # then abort the s frame and give the F bit to the i frame
                self._logger_debug(f"NL {self.si.address}: "
                    f"dropping s frame with F bit, giving it to i frame")
                self._outgoing_s_message = None
                self._have_remote_pf_bit = True
            elif (self.si.hdlc_class_name == cd.UNC and
                    self.si.station_role == dsr.PRIMARY and
                    ctl.poll_bit and dst != self.si.address and
                    self._outgoing_list_contains_i_frame()):
                # if we have the P bit and an S frame waiting to
                # send it AND we now have i frames waiting to send,
                # then abort the s frame and give the P bit to the i frame
                self._logger_debug(f"NL {self.si.address}: "
                    f"dropping s frame with P bit, giving it to i frame")
                self._outgoing_s_message = None
                self._have_pf_bit = True

            # if the outgoing S message is a RR and there are no queued
            # i frames, then wait to send the message to avoid sending an RR
            # after every incoming i frame
            if len(self._outgoing_list) == 0 or do_send_ack:
                now = datetime.datetime.now()
                if not self._last_arrival_time:
                    self._last_arrival_time = now
                reply_at = (self._last_arrival_time +
                            datetime.timedelta(seconds=self.si.reply_delay_ms/1000.0))
                if reply_at < now or do_send_ack:
                    if self.logger:
                        reply_at_str = f"reply_at={reply_at:'%S.%f'}, "
                        if reply_at < now:
                            reply_at_str = (f"reply_delay_ms="
                                f"{self.si.reply_delay_ms}, last_arrival_time="
                                f"{self._last_arrival_time:'%S.%f'}, "
                                f"reply_at={reply_at:'%S.%f'}, ")
                        do_send_ack_str = f"do_send_ack={do_send_ack}"
                        self._logger_debug(f"NL {self.si.address}: "
                            f"{reply_at_str}{do_send_ack_str}")
                    self._send_s_message_waiting()
                    return None
            else:
                self._logger_debug(f"NL {self.si.address}: "
                                   f"have s frame but not sending it")

        # if a timeout recovery was successful, wait for timeout recovery
        # method to update the outgoing list
        idle_line = False

        out_info = None
        self._outgoing_list_lock.acquire()
        try:
            for ii in range(len(self._outgoing_list)):
                out_info = None
                if self._timeout_recovery_result is True:
                    self._logger_debug(f"NL {self.si.address}: "
                        f"get_next_outgoing_message "
                        f"timeout_recovery_result=True")
                    return None

                out_info = self._outgoing_list[ii]
                cntl = out_info[1]
                is_final = out_info[6]

                if not cntl:
                    # special commands do not have a control value
                    del self._outgoing_list[ii]
                    break

                # do not send I or S frames when in Disconnected or
                # Initialzation modes
                if (self.operational_mode in [om.ADM, om.IM, om.NDM] and
                        (cntl.format == ControlField.I_FORMAT or
                         cntl.format == ControlField.S_FORMAT)):
                    out_info = None
                    continue
                # do not send I frames if the N(R) values is wrong
                elif (self._stop_i_frames_invalid_n_r and
                      cntl.format == ControlField.I_FORMAT):
                    out_info = None
                    continue
                # PRIMARY UNC and UAC stations do not transmit final i frames
                # until they have the P-bit
                elif (cntl.format == ControlField.I_FORMAT and
                      self.si.hdlc_class_name in [cd.UNC, cd.UAC] and
                      self.si.station_role == dsr.PRIMARY and
                      not idle_line and
                      ((self.si.data_communication == dc.TWO_WAY_ALTERNATE and
                        not self._have_pf_bit) or
                       (is_final and not self._have_pf_bit and
                        cntl.poll_bit == 0))):
                    self._logger_debug(f"NL {self.si.address}: "
                        f"primary says no, is_final={is_final}, "
                        f"have_pf_bit={self._have_pf_bit}")
                    return None
                # SECONDARY UNC stations do not transmit i frames until they
                # receive the P-bit from the PRIMARY
                elif (cntl.format == ControlField.I_FORMAT and
                      self.si.hdlc_class_name == cd.UNC and
                      self.si.station_role == dsr.SECONDARY and
                      not self._have_remote_pf_bit):
                    self._logger_debug(f"NL {self.si.address}: "
                        f"UNC secondary does not have remote_pf_bit")
                    return None
                elif (cntl.format == ControlField.I_FORMAT and
                      self.si.hdlc_class_name == cd.UAC and
                      self.si.station_role == dsr.SECONDARY and
                      self.si.data_communication == dc.TWO_WAY_ALTERNATE and
                      not self._have_remote_pf_bit and cntl.poll_bit == 1):
                    self._logger_debug(f"NL {self.si.address}: "
                        f"UAC secondary TWA does not have remote_pf_bit")
                    return None
                # Normal Response Mode and Secondary does not send until it
                # receives the Primary's P-bit (or it doesn't have the P-bit
                # because it is returning it in the message)
                elif (self.operational_mode == om.NRM and
                        self.si.station_role == dsr.SECONDARY and
                      (not self._have_remote_pf_bit and cntl.poll_bit == 0)):
                    self._logger_debug(f"NL {self.si.address}: "
                        f"secondary NRM does not have remote_pf_bit and "
                        f"cntl.poll_bit == 0")
                    return None
                del self._outgoing_list[ii]
                break
        finally:
            self._outgoing_list_lock.release()
        return out_info

    def _get_sn_range(self, start_sn, end_sn):
        if end_sn < 0:
            return []
        if start_sn == end_sn:
            accpt_rng = [end_sn]
        elif start_sn < end_sn:
            accpt_rng = list(range(start_sn, end_sn+1))
        else:
            accpt_rng = list(range(0, end_sn+1)) + list(range(
                start_sn, self.sn_mod))
        return accpt_rng

    def _hold_incoming_message(self, rx_address, rx_control, rx_message):
        v_r = rx_control.send_sequence_number
        self._hold_incoming_messages[v_r] = ([rx_address], rx_control,
                                             rx_message)
        self._logger_debug(f"NL {self.si.address}: holding N(S)={v_r}")
        return

    def _insert_outgoing_message_at_front(self, message_id, control,
                                          destination, msg, tx_attempt=0,
                                          final=None):
        in_msg = (message_id, control, destination, msg, tx_attempt,
                  NetworkLayer.WRITE, final)

        self._logger_debug(f"NL {self.si.address}: "
            f"inserting message_id={message_id} at front of the outgoing_list")

        self._outgoing_list_lock.acquire()
        try:
            self._outgoing_list.insert(0, in_msg)
        finally:
            self._outgoing_list_lock.release()

    def _logger_debug(self, msg):
        if self.logger and msg != self._last_logger_message:
            self.logger.debug(msg)
            self._last_logger_message = msg
        return

    def _next_v_s(self):
        nv = (self.v_s + 1) % self.sn_mod
        return nv

    def _outgoing_list_contains_i_frame(self):
        res = False
        self._outgoing_list_lock.acquire()
        for out_info in self._outgoing_list:
            cntl = out_info[1]
            if (self._stop_i_frames_invalid_n_r and
                    cntl.format == ControlField.I_FORMAT):
                self.logger.error(f"NL {self.si.address}: "
                                  f"outgoing_list is stop i frames")
                continue
            elif cntl.format == ControlField.I_FORMAT:
                res = True
                break
        self._outgoing_list_lock.release()
        return res

    def _outgoing_list_contains_final_i_frame(self):
        res = False
        self._outgoing_list_lock.acquire()
        for out_info in self._outgoing_list:
            cntl = out_info[1]
            final = out_info[6]
            if (self._stop_i_frames_invalid_n_r and
                    cntl.format == ControlField.I_FORMAT):
                self.logger.error(f"NL {self.si.address}: "
                                  f"outgoing_list is stop i frames")
                continue
            elif cntl.format == ControlField.I_FORMAT and final is True:
                res = True
                break
        self._outgoing_list_lock.release()
        return res

    def _p_bit_received(self, address, control):
        is_response = True
        if address in self.all_addresses:
            is_response = False  # it is a command

        if ((control.format == ControlField.I_FORMAT or
                control.format == ControlField.S_FORMAT) and
                control.poll_bit):

            # if a timer was set for a missing poll bit, clear it
            if self._timeout_poll_bit_expected:
                self._timeout_poll_bit_expected = None

            if is_response:
                # they are returning our Poll bit
                self._have_pf_bit = True
                self._have_pf_bit_time = None
                if self.delay_pf_bit:
                    self._delay_pf_bit = True

                # checkpoint recovery, received message with the same N(R) as
                # when the Poll bit was sent
                self._logger_debug(f"NL {self.si.address}: "
                    f"Poll bit - received "
                    f"N(S)={control.send_sequence_number}/"
                    f"N(R)={control.receive_sequence_number} in "
                    f"{control.sstr(is_response)}, checkpoint N(S)/N(R)="
                    f"{self._checkpoint_n_s}/{self._checkpoint_n_r}")

                # don't do checkpoint if the remote is not ready
                remote_ready = self.remote_ready_to_receive
                if (control.format == ControlField.S_FORMAT and
                        control.supervisor_function ==
                        se.RNR):
                    remote_ready = False

                if (control.receive_sequence_number == self._checkpoint_n_r and
                        control.receive_sequence_number != self._checkpoint_n_s
                        and remote_ready and
                        not self._timeout_recovery_in_progress and
                        not (self.si.enabled_option_2 or
                             self.si.enabled_option_3_1 or
                             self.si.enabled_option_3_2 or
                             self.si.enabled_option_3_3)):
                    self._logger_debug(f"NL {self.si.address}: "
                        f"Checkpoint recovery triggered, "
                        f"starting checkpoint_recovery+1")
                    self._abort_last_message("Checkpoint")
                    self.checkpoint_recovery = True
                    self.count_checkpoint_recovery += 1
                    self._logger_debug(f"NL {self.si.address}: "
                        f"p_bit_received check_retransmit_frame_timeouts")
                    self._check_retransmit_frame_timeouts()
            else:
                # they are sending their Poll bit
                self._have_remote_pf_bit = True
                if (self.si.hdlc_class_name == cd.UAC and
                        self.si.station_role == dsr.SECONDARY):
                    if (control.format == ControlField.I_FORMAT and
                            self._last_f_bit_n_r == control.receive_sequence_number and
                            not self._retransmission_in_progress()):
                        self.f_bit_recovery = True
                    self._last_f_bit_n_r = control.receive_sequence_number
                self._logger_debug(f"NL {self.si.address}: "
                                   f"Poll bit - Remote received")
        self._logger_debug(f"NL {self.si.address}: _p_bit_received, "
            f"P={self._have_pf_bit}, F={self._have_remote_pf_bit}")
        return is_response

    def _p_bit_sent(self, control, force_p_bit=None):

        if (self.si.hdlc_class_name == cd.UNC or
                (self.si.hdlc_class_name == cd.UAC and
                 self.si.station_role == dsr.SECONDARY) or 
                self.si.data_communication == dc.TWO_WAY_ALTERNATE):
            return self._p_bit_sent_unblanced(control, force_p_bit)

        has_option_3_2_or_3_3 = False
        if self.si.enabled_option_3_2 or self.si.enabled_option_3_3:
            has_option_3_2_or_3_3 = True

        now = datetime.datetime.now()

        address = self.si.address
        if not self.ready_to_receive:
            # self._logger_debug(f"NL {self.si.address}: not ready to receive")
            if self._have_remote_pf_bit:
                control.poll_bit = 1
                self._have_remote_pf_bit = False
                address = self.si.address
            else:
                control.poll_bit = 0
                address = self.si.address
        else:  # ready to receive
            if control.format == ControlField.I_FORMAT:
                # self._logger_debug(f"NL {self.si.address}: I ready to receive, "
                #                       f"P={self._have_pf_bit}, "
                #                       f"F={self._have_remote_pf_bit}")
                if self._have_pf_bit and not has_option_3_2_or_3_3:
                    address = self._destination
                    self._checkpoint_n_r = self._last_received_n_r
                    self._checkpoint_n_s = self.v_s
                    if self._delay_pf_bit:
                        self._delay_pf_bit = False
                        control.poll_bit = 0
                        self._logger_debug(f"NL {self.si.address}: "
                            f"Poll bit - not sent, checkpoint N(R)"
                            f"={self._checkpoint_n_r}")
                    else:
                        control.poll_bit = 1
                        self._have_pf_bit = False
                        # self._have_pf_bit_time = now
                        self._logger_debug(f"NL {self.si.address}: "
                            f"Poll bit - sent, checkpoint N(R)="
                            f"{self._checkpoint_n_r}")
                elif (has_option_3_2_or_3_3 and self._have_pf_bit and
                        self._srej_n_r_list and
                        control.send_sequence_number == self._srej_n_r_list[-1]):
                    self._logger_debug(f"NL {self.si.address}: "
                                       f"Poll bit - 3.2|3.3 sent")
                    control.poll_bit = 1
                    self._have_pf_bit = False
                    # self._have_pf_bit_time = now
                    self._srej_n_r_list = []
                    address = self._destination
                elif self._have_remote_pf_bit:
                    self._logger_debug(f"NL {self.si.address}: "
                                       f"Poll bit - Remote sent")
                    control.poll_bit = 1
                    self._have_remote_pf_bit = False
                    address = self.si.address
                else:
                    self._logger_debug(f"NL {self.si.address}: "
                                       f"Poll bit - None")
                    control.poll_bit = 0
                    address = self._destination
                    # if there is an outgoing RR waiting to be sent, and it
                    # has an F-bit, put it on the outgoing I frame
                    if self._outgoing_s_message:
                        destination, ctl, _, _ = self._outgoing_s_message
                        if ctl.supervisor_function == se.RR and ctl.poll_bit:
                            self._outgoing_s_message = None
                            control.poll_bit = 1
                            address = destination
            elif control.format == ControlField.S_FORMAT:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: "
                                      f"Poll bit for S frame moved")

        if (control.format == ControlField.I_FORMAT and
                (self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                 self.si.enabled_option_3_3)):
            if control.poll_bit:
                self._srej_n_r_sent_since_p_bit = []
            if not self._have_pf_bit:
                self._srej_n_r_sent_since_p_bit.append(control.send_sequence_number)

        self._logger_debug(f"NL {self.si.address}: _p_bit_sent, "
            f"P={self._have_pf_bit}, F={self._have_remote_pf_bit}")

        return address

    def _p_bit_sent_unblanced(self, control, force_p_bit):
        control.poll_bit = 0
        # the SECONDARY in UNC does not know the PRIMARY address because
        # the SECONDARY sends only respones and the PRIMARY sends only
        # commands.
        if self.si.station_role == dsr.SECONDARY:
            address = self.si.address
            if control.format == ControlField.S_FORMAT:
                if ((self._have_remote_pf_bit and
                     not self._outgoing_list_contains_i_frame()) or force_p_bit):
                    control.poll_bit = 1
                    self._have_remote_pf_bit = False
                    self._logger_debug(f"NL {self.si.address}: Poll bit - "
                                       f"U1 force_p_bit={force_p_bit}")
            else:
                # if self._have_remote_pf_bit and force_p_bit:
                if ((self.si.hdlc_class_name == cd.UNC and
                     self._have_remote_pf_bit and force_p_bit) or
                    (self.si.hdlc_class_name == cd.UAC and
                     self._have_remote_pf_bit or force_p_bit)):
                    control.poll_bit = 1
                    self._have_remote_pf_bit = False
                    self._logger_debug(f"NL {self.si.address}: Poll bit - "
                                       f"U2 force_p_bit={force_p_bit}")
            return address
        # else:  # PRIMARY
        address = self._destination

        if control.format == ControlField.S_FORMAT:
            if ((self.si.hdlc_class_name == cd.UNC and
                 (self._have_pf_bit or force_p_bit)) or
                 (self.si.hdlc_class_name == cd.UAC and
                  force_p_bit)):
                control.poll_bit = 1
                self._have_pf_bit = False
                # don't start this timer until the s message is sent
                # self._have_pf_bit_time = datetime.datetime.now()
                self._checkpoint_n_r = self._last_received_n_r
                self._checkpoint_n_r = -1
                self._checkpoint_n_s = self.v_s
                self._logger_debug(f"NL {self.si.address}: Poll bit - "
                                   f"U3 force_p_bit={force_p_bit}")
        else:
            if (self._have_pf_bit and (force_p_bit or
                    (self.si.hdlc_class_name == cd.UNC and
                     self.si.station_role == dsr.PRIMARY and
                     self.si.data_communication == dc.TWO_WAY_SIMULTANEOUS
                            and force_p_bit is not False))):
                control.poll_bit = 1
                self._have_pf_bit = False
                # self._have_pf_bit_time = datetime.datetime.now()
                self._checkpoint_n_r = self._last_received_n_r
                self._checkpoint_n_s = self.v_s
                self._logger_debug(f"NL {self.si.address}: Poll bit - "
                                   f"U4 force_p_bit={force_p_bit}")

        self._logger_debug(f"NL {self.si.address}: Poll bit - returning "
            f"control.poll_bit={control.poll_bit}, final={force_p_bit}, "
            f"P={self._have_pf_bit}, F={self._have_remote_pf_bit}")
        return address

    def _read(self, format, blocking=False):
        addr = []
        cntl = None
        info = bytearray()

        if self.system_failure:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: read called during "
                                  f"System Failure")
            return addr, cntl, info

        # if testing, do not block indefinitely
        if self.test_enabled.is_set():
            _time_end = datetime.datetime.now() + datetime.timedelta(seconds=5)
        while not self.do_stop.is_set():
            self._incoming_list_lock.acquire()
            for iii in range(len(self._incoming_list)):
                addr, cntl, info = self._incoming_list[iii]
                if cntl.format == format:
                    del self._incoming_list[iii]
                    break
                else:
                    addr = []
                    cntl = None
                    info = bytearray()
            self._incoming_list_lock.release()

            if cntl:
                # if we cleared space in the incoming queue,
                # set ready_to_receive to True and send a RR s frame
                send_rr = False
                if self.INCOMING_QUEUE_FULL in self.receive_not_ready_list:
                    self.receive_not_ready_list.remove(self.INCOMING_QUEUE_FULL)
                    if self.ready_to_receive:
                        send_rr = True

                if (send_rr and
                        self.operational_mode in [om.ABM, om.ARM, om.NRM]):
                    sf = se.RR
                    pf = 0
                    destination = self.si.address
                    is_response = True
                    if (self._have_pf_bit and self._destination !=
                            AddressField.NO_STATION_INT):
                        pf = 1
                        destination = self._destination
                        self._have_pf_bit = False
                        # self._have_pf_bit_time = datetime.datetime.now()
                        is_response = False
                    s_cntl = ControlField(ControlField.S_FORMAT, poll_bit=pf,
                                          receive_sequence_number=self.v_r,
                                          supervisor_function=sf)
                    self._logger_debug(f"NL {self.si.address}: "
                            f"read sending {se.to_string(sf)} "
                            f"message {destination},{s_cntl.sstr(is_response)}")
                    self._outgoing_s_message = (destination, s_cntl, b"",
                                                False)

                if not addr or not cntl:
                    if self.logger:
                        self.logger.error(f"NL {self.si.address}: read "
                            f"somehow got nothing")
                    continue
                break  # out of while loop
            if not blocking:
                break
            # if no message and blocking, check if the link is still up
            if self.operational_mode in [om.IM, om.ADM, om.NDM]:
                self._logger_debug(
                    f"NL {self.si.address}: link is down")
                return addr, cntl, info

            if self.test_enabled.is_set():
                # this statement is used only when testing, to make sure a
                # read call in a failed test does not block forever
                assert datetime.datetime.now() > _time_end, \
                    f"NL {self.si.address}: testing read time-out"
            time.sleep(0.001)
        if (not addr or not cntl) and blocking and not self.do_stop.is_set():
            if self.logger:
                self.logger.error(f"NL {self.si.address}: read "
                    f"somehow returning nothing: {addr}/{cntl}/{info}")
        return addr, cntl, info

    def _receive_frame(self, rx_address, rx_control, rx_message, out_info=None):
        # this is needed in a few places
        is_response = True
        if rx_address in self.all_addresses:
            is_response = False  # it is a command

        self._logger_debug(f"NL {self.si.address}: got a frame {rx_address},"
                              f"{rx_control.to_string(is_response)}")

        if rx_control.format == ControlField.I_FORMAT:
            self.count_i_frames_received += 1
        elif rx_control.format == ControlField.U_FORMAT:
            self.count_u_frames_received += 1
        elif rx_control.format == ControlField.S_FORMAT:
            self.count_s_frames_received += 1

        if self.system_failure:
            # if in system failure, send DM and do nothing else
            self._logger_debug(f"NL {self.si.address}: is in "
                                  f"system failure, sending DM")
            self._send_dm(rx_control.poll_bit, hdlc_parameters_flag=True,
                          mode_and_modulus_flag=True,
                          msg=b"system failure")
            return out_info

        if (0 < self.si.maximum_information_field_len_rx < len(rx_message) and
              (rx_control.format == ControlField.I_FORMAT or
               (rx_control.format == ControlField.U_FORMAT and
                (rx_control.modifier == command_encodings.UI or
                 rx_control.modifier == command_encodings.UIH or
                 rx_control.modifier == command_encodings.TEST or
                 rx_control.modifier == command_encodings.XID)))):
            # check the incoming frame does not exceed the buffer size,
            # if it does send a FRMR
            # 5.5.3.4.2 Frame reject (FRMR) response
            # b) the receipt of an I/UI/UIH command or response, or Test, or XID
            # command or response with an information field which exceeds the
            # maximum information field length
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                                  f"information field size exceeds max")
            self.error_max_information_field_length_count += 1
            self._send_frmr(rx_address, rx_control,
                            information_size_exceeded_flag=1)
            return out_info

        # handle these messages first because they are handled the same
        # regardless of the operational mode. If the option is not enabled
        # the message will be handled later through a FRMR
        if (self.si.enabled_option_12 and
                rx_control.format == ControlField.U_FORMAT and
                rx_control.modifier == command_encodings.TEST):
            self._receive_test_frame(rx_address, rx_control, rx_message,
                                     is_response)
            return out_info
        elif (self.si.enabled_option_5 and is_response and
              rx_control.format == ControlField.U_FORMAT and
              rx_control.modifier == command_encodings.RIM):
            self._receive_request_initialization_frame(rx_address, rx_control,
                                                       rx_message, is_response)
            return out_info
        elif (self.si.enabled_option_5 and not is_response and
              rx_control.format == ControlField.U_FORMAT and
              rx_control.modifier == command_encodings.SIM):
            self._receive_set_initialization_frame(rx_address, rx_control,
                                                   rx_message, is_response)
            return out_info
        elif (self.si.enabled_option_6 and not is_response and
              rx_control.format == ControlField.U_FORMAT and
              rx_control.modifier == command_encodings.UP):
            self._receive_poll_frame(rx_address, rx_control,
                                     rx_message, is_response)
            return out_info
        elif (self.si.enabled_option_1 and
              rx_control.format == ControlField.U_FORMAT and
              rx_control.modifier == command_encodings.XID):
            self._receive_xid_frame(rx_address, rx_control,
                                    rx_message, is_response)
            return out_info

        # Send the message the method depending upon the frame type and
        # operational mode
        if (rx_control.format == ControlField.U_FORMAT and
              self.operational_mode in [om.ADM, om.NDM]):
            # if a U frame in disconnected mode
            self._receive_u_frame_disconnected(rx_address, rx_control,
                                               rx_message, is_response)
            return out_info
        elif (rx_control.format == ControlField.U_FORMAT and
              self.operational_mode == om.IM):
            # if a U frame in initialization mode
            self._receive_u_frame_initialization(rx_address, rx_control,
                                                 rx_message, is_response)
            return out_info
        elif ((rx_control.format == ControlField.I_FORMAT or
               rx_control.format == ControlField.S_FORMAT) and
              self.operational_mode in [om.ADM, om.IM, om.NDM]):
            # if an I or S frame and in initialization or disconnected mode
            if self.logger:
                frame_str = rx_message
                if not frame_str:
                    frame_str = ""
                else:
                    try:
                        if len(frame_str) > 10:
                            frame_str = f': "{frame_str[:10].decode()} ..."'
                        else:
                            frame_str = f': "{rx_message.decode()}"'
                    except UnicodeDecodeError:
                        frame_str = f': {binascii.hexlify(rx_message[:7])}'
                self._logger_debug(f"NL {self.si.address}: "
                    f"dropping frame "
                    f"{rx_address},{rx_control.sstr(is_response)} "
                    f"received while in {self.operational_mode}{frame_str}")
            return out_info
        # else connected mode:

        if self._timeout_recovery_in_progress:
            # if we sent a timeout probe and received a response with the F
            # bit set, then the probe was successful.
            if is_response and rx_control.poll_bit:
                self._timeout_recovery_result = True
                self._logger_debug(f"NL {self.si.address}: setting "
                                      f"timeout_recovery_result=True")

        # record the poll/final bit
        is_response = self._p_bit_received(rx_address, rx_control)

        if rx_control.format in [ControlField.I_FORMAT, ControlField.S_FORMAT]:
            # removing acknowledged i frames
            if not self._remove_acked_frames(rx_address, rx_control):
                # remove_acked_frames only fails if there is an N(R) failure
                # that requires the link to be reset
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: "
                        f"remove_acked_frames failed")
                return out_info

            if self._have_pf_bit_time:
                # received a frame, the remote is still alive, update the pf
                # bit timeout time
                self._have_pf_bit_time = datetime.datetime.now()

        # check if the P-bit identifies lost frames
        if (rx_control.format in [ControlField.I_FORMAT,
                                  ControlField.S_FORMAT] and
                rx_control.poll_bit):
            check_for_missing = False
            _tmp_v_s = self.v_s
            if self.si.data_communication == dc.TWO_WAY_ALTERNATE:
                check_for_missing = True
                _tmp_v_s = self._next_v_s()
            elif len(self._write_i_frame_timeouts.keys()) == self.sn_mod-1:
                # see Example B.8.1.1.2
                self._logger_debug(f"NL {self.si.address}: "
                    f"modulo count exhausted, happens if REJ/SREJ "
                    f"frame is lost")
                if not (self.si.enabled_option_3_1 or
                        self.si.enabled_option_3_2 or
                        self.si.enabled_option_3_3):
                    check_for_missing = True

            self._logger_debug(f"NL {self.si.address}: "
                f"check for missing sequence numbers={check_for_missing}, "
                f"({rx_control.receive_sequence_number}, {_tmp_v_s})")
            if check_for_missing:
                missing_rng = self._get_sn_range(
                    rx_control.receive_sequence_number, _tmp_v_s)
                self._logger_debug(f"NL {self.si.address}: "
                    f"missing sequence numbers "
                    f"({rx_control.receive_sequence_number}, {_tmp_v_s})="
                    f"{missing_rng}")

                # if len(missing_rng) > 0:
                if len(missing_rng) > 1:
                    self._logger_debug(f"NL {self.si.address}: "
                            f"missing sequence numbers {missing_rng}, "
                            f"starting checkpoint_recovery+1")
                    self.checkpoint_recovery = True
                    self.count_checkpoint_recovery += 1
                    self._logger_debug(
                            f"NL {self.si.address}: receive_frame calling "
                            f"check_retransmit_frame_timeouts()")
                    self._check_retransmit_frame_timeouts()

        if self.logger:
            f_type = "ERROR"
            if rx_control.format == ControlField.I_FORMAT:
                f_type = "i"
            elif rx_control.format == ControlField.U_FORMAT:
                f_type = "u"
            elif rx_control.format == ControlField.S_FORMAT:
                f_type = "s"
            frame_str = ""
            cmd_res_str = "command"
            if is_response:
                cmd_res_str = "response"

            if (rx_message and (rx_control.format == ControlField.I_FORMAT) or
                    (rx_control.format == ControlField.U_FORMAT and
                     (rx_control.modifier == command_encodings.UI or
                      rx_control.modifier == command_encodings.UIH))):
                try:
                    if len(frame_str) > 10:
                        frame_str = f': "{frame_str[:10].decode()} ..."'
                    else:
                        frame_str = f': "{rx_message.decode()}"'
                except UnicodeDecodeError:
                    frame_str = f': {binascii.hexlify(rx_message[:7])}'
            elif (rx_message and rx_control.format == ControlField.S_FORMAT and
                    rx_control.supervisor_function == se.SREJ):
                srjf = SelectiveRejectField(self.si)
                srjf.from_bytes(rx_message)
                frame_str = f"{srjf}"
            self._logger_debug(f"NL {self.si.address}: receive {f_type} frame "
                f"{cmd_res_str} {rx_address},{rx_control.sstr(is_response)}, "
                f"{rx_control.to_string(is_response)}{frame_str}")

        if rx_control.format == ControlField.I_FORMAT:
            self._receive_i_frame(rx_address, rx_control, rx_message,
                                  is_response)
        elif rx_control.format == ControlField.S_FORMAT:
            self._receive_s_frame(rx_control, rx_message, is_response)
        else:
            self._receive_u_frame(rx_address, rx_control, rx_message,
                                  is_response)
        return out_info

    def _receive_frmr(self, rx_address, rx_control, rx_message, is_response):
        self.count_frmr_received += 1
        self._logger_debug(f"NL {self.si.address}: received FRMR, "
                              f"rx_control={rx_control.sstr(is_response)}")
        if self.operational_mode in [om.ADM, om.NDM, om.IM]:
            self._logger_debug(f"NL {self.si.address}: ignoring FRMR, "
                                  f"not in operational mode")
            return
        frmr = FrameRejectInformation(self.si)
        frmr.from_bytes(rx_message)
        self._logger_debug(f"NL {self.si.address}: {frmr}")

        if frmr.control_undefined_flag:
            self._logger_debug(f"NL {self.si.address}: control undefined: "
                                  f"0x{frmr.rejected_control:02x}")
            # possibly add the invalid control to a list and do not allow the
            # station to send that message type?
            if frmr.response_error:
                # the invalid control was a response frame
                pass
            else:
                # the invalid control was a command
                pass

        if frmr.invalid_information_flag:
            self._logger_debug(f"NL {self.si.address}: invalid information")
            # the rejected control contained an information field, which is
            # not permitted for that command/response
            if frmr.response_error:
                # response frame contained an information field, which is not
                # permitted
                pass
            else:
                # command frame contained an information field, which is not
                # permitted
                pass
            # possibly add checks for the message type when generting the
            # command/response?

        if frmr.information_size_exceeded_flag:
            self._logger_debug(f"NL {self.si.address}: information size "
                                  f"exceeded")
            # possibly adjust the maximum information field size downwards?

        if frmr.invalid_n_r_flag:
            self._logger_debug(f"NL {self.si.address}: frame rejected "
                                  f"due to invalid N(R)")
            if self.si.enabled_option_11:
                self._send_rset(rx_address)
            else:
                self.setup_data_link(rx_address)
        return

    def _receive_optional_information_subfields(self, rx_message):
        iff = None
        if rx_message:
            # extract information
            iff = InformationField(self.si,
                format_identifier=InformationField.GENERAL_PURPOSE_XID_FI)
            index = iff.from_bytes(rx_message)
            if not index:
                if self.logger:
                    self.logger.error(
                        f"NL {self.si.address}: information subfield "
                        f"that failed to decode: "
                        f"{binascii.hexlify(rx_message)}")
                return iff

        if iff:
            self._logger_debug(f"NL {self.si.address}: iff={iff}")

        return iff

    def _receive_i_frame(self, rx_address, rx_control, rx_message, is_response):
        """
        6.12.4.2.2 Receiving I frames

        When a combined station receives a correctly in-sequence I frame,
        i.e., N(S) equals the reveive state variable V(R) that it can accept,
        the combined station shall increment its recieve state variable V(R), and
        take one of the following actions

        a) if information is available for transmission and the remote
        combined station is ready to receive, it shall act as described in
        6.12.4.2.1 and ACK the received I frame(s) by setting N(R) in the
        control field to the next transmitted I frame to the value of V(R)
        Note - a) is performed in the _write_i_frame method, not here.

        b) if information is NOT available for transmission, but the combined
        station is ready to receive I frames, the combined station shall send
        an RR frame and ACK the received I frame(s) by setting N(R) to the
        value of V(R)

        c) if the combined station is NOT ready to receive further I frames,
        the combined station may send an RNR frame and ACK the received I
        frame(s) by setting the N(R) to value of V(R)

        If the combined station is NOT able to accept the correctly received
        I frame(s), V(R) shall not be incremented and the station may send
        a RNR frame with N(R) set to the value of V(R)

        6.12.4.2.4 Combined station receiving acknowledgements

        A combined station receiving an I, RR or RNR frame with a valid N(R)=x
        shall treat as acknowledged all previously transmitted I frames up to
        and including the I frame transmitted with N(S) equal to x-1.

        Previous I frames stored in:
            self._write_i_frame_timeouts[datetime.datetime.now()] =
                (tx_attempt, message_id, destination, control, msg)

        :param rx_address:
        :param rx_control:
        :param rx_message:
        :return:
        """
        if self.si.enabled_option_8 and rx_address not in self.all_addresses:
            # Option 8 deletes I response
            # if the address IS NOT one of this node's addresses the i
            # frame is being sent as a response
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: Option 8 does not allow I frame "
                    f"responses, dropping received i frame")
            self.error_dropped_i_frame_response_count += 1
            return

        if self.si.enabled_option_9 and rx_address in self.all_addresses:
            # Option 9 deletes I command
            # if the address IS one of this node's addresses the i
            # frame is being sent as a command
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: Option 9 does not allow I frame "
                    f"commands, dropping received i frame")
            self.error_dropped_i_frame_command_count += 1
            return

        if not self._check_sequence_numbers(rx_control):
            # drop the frame if the sequence number is incorrect,
            # or hold it if using SREJ
            if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2
                    or self.si.enabled_option_3_3):
                self._hold_incoming_message(rx_address, rx_control,
                                            rx_message)
            else:
                # clear this so a possibly duplicate S message gets sent
                self._last_outgoing_s_message = None
                self._logger_debug(f"NL {self.si.address}: dropping "
                                  f"{rx_control.sstr(is_response)}")

            if (not self._outgoing_list_contains_i_frame() or (
                    self.si.enabled_option_2 or self.si.enabled_option_3_1 or
                    self.si.enabled_option_3_2 or self.si.enabled_option_3_3)):
                self._logger_debug(f"NL {self.si.address}: receive_i_frame "
                        f"no outgoing/held i frames, or using "
                        f"Option 2, 3.1, 3.2, 3.3")
                self._write_s_frame_n_s_failure(rx_control.poll_bit)
            self.count_i_frames_dropped += 1
            self._logger_debug(f"NL {self.si.address}: dropped i frame count="
                              f"{self.count_i_frames_dropped}")
            return

        if not self.ready_to_receive:
            self._logger_debug(f"NL {self.si.address}: receive_i_frame "
                                  f"not ready_to_receive, dropping frame")
            self._write_s_frame(se.RNR, self.v_r)
            return

        self._incoming_list_lock.acquire()
        try:
            if len(self._incoming_list) >= self.si.window_size_rx:
                # the receive window is full, can not accept the message
                if self.logger:
                    self.logger.error(
                        f"NL {self.si.address}: not ready to receive, incoming "
                        f"queue full 1")
                if self.INCOMING_QUEUE_FULL in self.receive_not_ready_list:
                    return
                self.receive_not_ready_list.append(self.INCOMING_QUEUE_FULL)
                self.error_incoming_queue_full_count += 1
                sf = se.RNR
                self._write_s_frame(sf, self.v_r)
                return

            self._incoming_list.append((rx_address, rx_control, rx_message))
            # increment the recieve state variable V(R)
            sf = se.RR
            self.v_r = (self.v_r + 1) % self.sn_mod
        finally:
            self._incoming_list_lock.release()

        if is_response:
            self.count_i_frames_response_received += 1

        if not self.remote_ready_to_receive:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: remote not ready")
            return

        if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2
                or self.si.enabled_option_3_3):
            # if using SREJ, check if we can accept the next held messages
            last_v_r = self.v_r - 1
            while last_v_r != self.v_r:
                last_v_r = self.v_r
                try:
                    held_msg = self._hold_incoming_messages[self.v_r]
                    rx_addr, rx_cntl, rx_info = held_msg
                except KeyError:
                    rx_addr = []
                    rx_cntl = None
                    rx_info = b""
                if rx_cntl and self._check_sequence_numbers(rx_cntl):
                    del self._hold_incoming_messages[self.v_r]

                    self._incoming_list_lock.acquire()
                    try:
                        if self.logger:
                            is_r = True
                            if rx_addr in self.all_addresses:
                                is_r = False
                            self._logger_debug(
                                f"NL {self.si.address} putting held message "
                                f"{rx_cntl.sstr(is_r)} "
                                f"into incoming queue")

                        if len(self._incoming_list) >= self.si.window_size_rx:
                            # the receive window is full, can not accept the message
                            if self.logger:
                                self.logger.error(
                                    f"NL {self.si.address}: not ready to receive, incoming "
                                    f"queue full 2")
                            if self.INCOMING_QUEUE_FULL in self.receive_not_ready_list:
                                return
                            self.receive_not_ready_list.append(
                                self.INCOMING_QUEUE_FULL)
                            self.error_incoming_queue_full_count += 1
                            sf = se.RNR
                            self._write_s_frame(sf, self.v_r)
                            return

                        self._incoming_list.append((rx_addr, rx_cntl, rx_info))
                        # increment the recieve state variable V(R)
                        sf = se.RR
                        self.v_r = (self.v_r + 1) % self.sn_mod
                    finally:
                        self._incoming_list_lock.release()

                    try:
                        _tidx = self._srej_sent_n_r_list.index(
                            rx_cntl.send_sequence_number)
                        del self._srej_sent_n_r_list[_tidx]
                    except ValueError:
                        pass

            try:
                _tidx = self._srej_sent_n_r_list.index(
                    rx_control.send_sequence_number)
                del self._srej_sent_n_r_list[_tidx]
            except ValueError:
                pass

            # if there are no more missing N(R) and there is a waiting
            # SREJ message, delete it
            if self.si.enabled_option_3_1:
                if not self._srej_sent_n_r_list and self._outgoing_s_message:
                    _, ctl, _, isr = self._outgoing_s_message
                    if ctl.supervisor_function == se.SREJ:
                        self._outgoing_s_message = None
                        if ctl.poll_bit:
                            if isr:
                                self._have_remote_pf_bit = True
                            else:
                                self._have_pf_bit = True
                        self._logger_debug(f"NL {self.si.address}: "
                            f"deleting waiting SREJ message")

        if self._outgoing_list_contains_i_frame():
            # check if there are i frames queued up for transmission,
            # if there is one, do not send an RR, it will be ACKed in
            # the upcoming i frame
            self._logger_debug(f"NL {self.si.address}: out i frames, not "
                                  f"sending S frame")
            return

        if self.si.enabled_option_3_2 or self.si.enabled_option_3_3:
            if ((self._srej_sent_n_r_list and
                    rx_control.send_sequence_number in self._srej_sent_n_r_list and
                    rx_control.send_sequence_number != self._srej_sent_n_r_list[-1]) and
                    rx_control.poll_bit == 0):
                # if the received frame was requested in a SREJ but it wasn't the
                # last requested message, don't send a RR (wait for the last
                # requested SN), if the poll bit is set then send an RR
                self._logger_debug(f"NL {self.si.address}: no out i frames, "
                                      f"sending S frame")
                return

        # UNC PRIMARY does not send Response unless it has the P bit
        if (self.si.hdlc_class_name == cd.UNC and
                self.si.station_role == dsr.PRIMARY and
                self.si.class_of_procedures[0][2] ==
                    dc.TWO_WAY_ALTERNATE and
                not self._have_pf_bit):
            self._logger_debug(f"NL {self.si.address}: Primary does not "
                                  f"have P bit, no S frame sent")
            return
        # UNC SECONDARY does not send Response unless it has the remote P bit
        elif (self.si.hdlc_class_name == cd.UNC and
                self.si.station_role == dsr.SECONDARY and
                # self.si.class_of_procedures[0][2] ==
                #     dc.TWO_WAY_ALTERNATE and
                not self._have_remote_pf_bit):
            if self._outgoing_s_message:
                _, ctl, _, _ = self._outgoing_s_message
                if ctl:
                    # update the receive_sequence_number
                    ctl.receive_sequence_number = (
                        rx_control.send_sequence_number + 1)
                    self._logger_debug(
                            f"NL {self.si.address}: Secondary does not "
                            f"have F bit, updating exist S frame to N(R)="
                            f"{ctl.receive_sequence_number}")
            else:
                self._logger_debug(f"NL {self.si.address}: Secondary does not "
                                  f"have F bit, no S frame sent")
            return

        # no i frames send an RR
        self._logger_debug(f"NL {self.si.address}: next out frame not an i "
                              f"frame, or using Option 8")
        if self.si.enabled_option_3_2 or self.si.enabled_option_3_3:
            self._write_s_frame_n_s_failure(rx_control.poll_bit)
        else:
            self._write_s_frame(sf, self.v_r)
        return

    def _receive_poll_frame(self, rx_address, rx_control, rx_message,
                            is_response):
        """
        5.5.3.3.9 The UP command shall be used to solicit response frames
        from secondary/combined stations
        """

        if not self.si.enabled_option_6:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Poll from {rx_address} is "
                    f"not supported")
            return

        if is_response:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Poll must be a command frame")
            return

        if (self.si.station_role == dsr.SECONDARY and
                rx_address not in self.all_addresses):
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Poll command not accepted by this node")
            return

        if (self.si.station_role == dsr.COMBINED and
                rx_address not in self.si.address):
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Poll command not addressed to this node")
            return

        self._logger_debug(f"NL {self.si.address}: Poll received {rx_address},"
                              f"{rx_control.sstr(is_response)},{rx_message}")

        self.count_poll_received += 1

        if self.poll_received_callback:
            self.poll_received_callback(rx_address, rx_control.poll_bit)

        return

    def _receive_request_initialization_frame(self, rx_address, rx_control,
                                              rx_message, is_response):
        if not self.si.enabled_option_5:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Request Initialization from {rx_address} is "
                    f"not supported")
            return

        if not is_response:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Request Initialization must be a response frame")
            return

        if self.si.station_role not in [dsr.PRIMARY, dsr.COMBINED, dsr.PEER]:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: RIM response received "
                                  f"by PRIMARY, COMBINED or PEER only")
            return

        self._logger_debug(f"NL {self.si.address}: request initialization "
                              f"frame received {rx_address},"
                              f"{rx_control.sstr(is_response)},{rx_message}")

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        # set mode to initialization_mode
        self.operational_mode = om.IM
        self._next_operational_mode = self.si.operational_mode

        self.count_request_initialization_received += 1

        send_sim = True
        if self.request_initialization_callback:
            send_sim = self.request_initialization_callback(rx_address)

        # Send the SIM command
        if send_sim:
            self.count_set_initialization_written += 1
            self.sxxm_command_sent = command_encodings.SIM
            sim_cntl = ControlField(ControlField.U_FORMAT,
                                    self.sxxm_command_sent, poll_bit=0)
            self._write_u_frame(message_id, sim_cntl, rx_address, b"", 0,
                                final=0)
        return

    def _receive_rset(self, rx_address, rx_control, rx_message, is_response):
        """
        5.5.3.3.12 Reset (RSET) command
        Upon acceptance of this command, the addressed combined station
        receive state variable shall be set to zero
        """
        self._logger_debug(f"NL {self.si.address}: received RSET, "
                              f"{rx_address},{rx_control.sstr(is_response)}, "
                              f"{rx_message}")
        self.count_rset_received += 1
        # clear all frame rejection conditions
        self.v_s = -1
        self._last_received_n_r = -1
        self._checkpoint_n_r = -1

        # zero out messages waiting to be transmitted
        self._logger_debug(f"NL {self.si.address}: dropping timeout waiting "
                              f"messages")
        self._write_i_frame_timeouts = dict()

        res = self._send_ua(rx_control.poll_bit,
                            hdlc_parameters_flag=True,
                            mode_and_modulus_flag=True)
        if res < 0:
            self._logger_debug(
                    f"NL {self.si.address}: write UA failed")
            return False

        # wait until after send_ua to clear these, otherwise i frames may be
        # sent before the UA response which resets the remote, trust me,
        # it happened
        self._stop_i_frames_invalid_n_r = False
        self.remote_ready_to_receive = True
        self.remote_ready_to_receive_transitioned = True

        return True

    def _receive_s_frame(self, rx_control, rx_message, is_response):
        """
        6.12.4.2.4 Combined station receiving acknowledgements

        A combined station receiving an I, RR or RNR frame with a valid N(R)=x
        shall treat as acknowledged all previously transmitted I frames up to
        and including the I frame transmitted with N(S) equal to x-1.

        Previous I frames stored in:
            self._write_i_frame_timeouts[datetime.datetime.now()] =
                (tx_attempt, message_id, destination, control, msg, final)

        :param rx_control:
        :param rx_message:
        :return:
        """
        # if it is a command and has the P bit set, clear the last outgoing s
        # message so a response is sent, even if it is a duplicate
        if not is_response and rx_control.poll_bit:
            self._last_outgoing_s_message = None

        if rx_control.supervisor_function == se.RR:
            if not self.remote_ready_to_receive:
                self.remote_ready_to_receive_transitioned = True
            self.remote_ready_to_receive = True
            self.count_receive_ready_received += 1
            if ((self.si.enabled_option_3_2 or self.si.enabled_option_3_3) and
                    rx_control.poll_bit):
                # if we receive a RR with a P bit, reset the sent n(r) list
                # so all missing sequence numbers are in the sent SREJ
                self._srej_sent_n_r_list = []
            if self.si.hdlc_class_name in [cd.UNC, cd.UAC]:
                # if the RR does not contain a F bit and it should, start a
                # recovery procedure
                if not rx_control.poll_bit and not self._have_pf_bit:
                    ex_t = (datetime.datetime.now() + datetime.timedelta(
                        seconds=self.si.reply_delay_ms/1000.0))
                    self._timeout_poll_bit_expected = ex_t
        elif rx_control.supervisor_function == se.RNR:
            self.remote_ready_to_receive = False
            self.count_receive_not_ready_received += 1
            if rx_control.poll_bit:
                # if this is an S message with the P bit set, clear the
                # last_outgoing_s_message so we don't drop the response as a
                # possible duplicate
                self._last_outgoing_s_message = None
            # if TWS and the RNR N(R) value is lower than our current V(S),
            # abort the current transmission
            # if Two-Way Simultaneous
            if self.si.data_communication == dc.TWO_WAY_SIMULTANEOUS:
                missing_rng = self._get_sn_range(
                    rx_control.receive_sequence_number, self._next_v_s())
                if len(missing_rng) > 1:
                    self._abort_last_message(f"RNR for SN={missing_rng}")
        elif (self.si.enabled_option_2 and
              rx_control.supervisor_function == se.REJ):
            self.count_reject_received += 1
            self._reject_received = True
            self._abort_last_message("Reject")
            # always take back the P/F bit if the REJected frame had it
            self._check_if_rejected_frame_had_pf_bit(rx_control)
            self._logger_debug(
                    f"NL {self.si.address}: receive_s_frame calling "
                    f"check_retransmit_frame_timeouts()")
            self._check_retransmit_frame_timeouts()
        elif ((self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
               self.si.enabled_option_3_3) and
              rx_control.supervisor_function == se.SREJ):
            self.count_selective_reject_received += 1
            new_n_r = rx_control.receive_sequence_number
            n_r_list = []
            if rx_message:
                srf = SelectiveRejectField(self.si)
                srf.from_bytes(rx_message)
                n_r_list = srf.n_r_list
            n_r_list.append(new_n_r)
            n_r_list = sorted(n_r_list)
            already_sent = True
            for n_r in n_r_list:
                if n_r not in self._srej_n_r_sent_since_p_bit:
                    already_sent = False
            self._logger_debug(f"NL {self.si.address}: rr={self._reject_received}, "
                f"new_n_r={new_n_r}, reject_last_n_r={self._reject_last_n_r}, "
                f"have_p={self._have_pf_bit}, n_r_list={n_r_list}, "
                f"_srej_n_r_sent_since_p_bit"
                f"={self._srej_n_r_sent_since_p_bit}, "
                f"already_sent={already_sent}")

            if self.si.station_role in [dsr.PRIMARY, dsr.SECONDARY]:
                if (self._reject_received and rx_control.poll_bit == 1 and
                        new_n_r == self._reject_last_n_r and already_sent):
                    # do not action if the SREJ has PF=1 and the new N(R) value
                    # is the same as the previous SREJ and the retransmitted
                    # frames contained a P or F bit
                    self._logger_debug(f"NL {self.si.address}: "
                        f"5.6.2.3.1.g.ps not actioning "
                        f"{rx_control.sstr(is_response)}")
                    return None
            elif self.si.station_role == dsr.COMBINED:
                if (self._reject_received and rx_control.poll_bit == 1 and
                        new_n_r == self._reject_last_n_r and already_sent):
                    # do not action if the SREJ has PF=1 and the new N(R) value
                    # is the same as the previous SREJ and the retransmitted
                    # frames contained a P or F bit
                    self._logger_debug(f"NL {self.si.address}: "
                        f"5.6.2.3.1.g.c not actioning "
                        f"{rx_control.sstr(is_response)}")
                    return None
            else:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: wtf? not a "
                                      f"supported station_role")
                return None

            # if (self.si.enabled_option_3_1 and
            #         not self.si.class_of_procedures[0][0] == cd.UNC):
            #     # it's stupid to use abort if using SREJ but they do it in
            #     # example B.9.2.8
            #     # don't abort if using multi-selective reject (according to
            #     # examples B.10
            #     self._abort_last_message("Selective Reject")
            self._check_if_rejected_frame_had_pf_bit(rx_control)
            self._reject_received = True
            self._reject_last_n_r = new_n_r
            self._check_srej_retransmit_frame_timeouts(rx_control, rx_message)

        # if the s frame is a command and the poll bit is set and there are not
        # outgoing i frames, OR its a command and we have the remote P
        # bit (this may be for NRM only), send a response
        if not is_response and (rx_control.poll_bit or
                                self._have_remote_pf_bit):
            if self._outgoing_list_contains_i_frame():
                # do not send an s frame, the poll bit will be returned in
                # the next i frame
                return None
            if (self.remote_ready_to_receive_transitioned and
                    len(self._write_i_frame_timeouts) > 0):
                # do not send an s frame if the remote just transitioned from
                # RNR to RR and there are i frames waiting to be re-transmitted
                return None
            self._logger_debug(f"NL {self.si.address}: "
                f"outgoing_list has no i frames, "
                f"{len(self._write_i_frame_timeouts)} frames "
                f"waiting for timeout")

            if ((self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                    self.si.enabled_option_3_3) and
                    (len(self._write_i_frame_timeouts) > 0 or
                     len(self._hold_incoming_messages))):
                self._write_s_frame_n_s_failure(rx_control.poll_bit)
                return None

            # there are no outgoing i frames
            if self.ready_to_receive:
                sf = se.RR
            else:
                sf = se.RNR
            self._write_s_frame(sf, self.v_r)
        # if it is a response, and it is returning the P bit, and there is an
        # S message command waiting to be sent, give it the P bit
        elif is_response and rx_control.poll_bit and self._outgoing_s_message:
            _, ctl, _, isr = self._outgoing_s_message
            if not isr and ctl.poll_bit == 0:
                self._logger_debug(f"NL {self.si.address}: "
                                  f"pass P/F bit to next S message")
                ctl.poll_bit = 1
                self._have_pf_bit = False

        return None

    def _receive_set_initialization_frame(self, rx_address, rx_control,
                                          rx_message, is_response):
        """
        5.5.3.3.8 The SIM command shall cause the addressed
        secondary/combined station to intiate a staion-specific procedure to
        initialize its data link layer control functions. No information is
        permitted with the SIM command. The secondary/combined station shall
        confirm acceptance of the SIM command by the transmission of a UA
        response at the first respond opportunity. Upon acceptance of this
        command, the secondary/combined station send and receive state
        variables shall be set to zero.

        When this command is performed, the responsibility for unacknowledged
        I frames assigned to the data link control reverts to a higher layer.
        """

        if not self.si.enabled_option_5:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Set Initialization from {rx_address} is "
                    f"not supported")
            return

        if is_response:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Set Initialization must be a command frame")
            return

        if (self.si.station_role not in [dsr.SECONDARY, dsr.COMBINED,
                                         dsr.TRIBUTARY, dsr.PEER]):
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Set Initialization command not accepted by this node")
            return

        self._logger_debug(f"NL {self.si.address}: set initialization frame "
                              f"received {rx_address},"
                              f"{rx_control.sstr(is_response)},{rx_message}")

        self.count_set_initialization_received += 1

        # set mode to initialization_mode
        self.operational_mode = self._next_operational_mode
        self._reset_link_state()

        self._send_ua(rx_control.poll_bit)
        return

    def _receive_test_frame(self, rx_address, rx_control, rx_message,
                            is_response):
        if not self.si.enabled_option_12:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"Test received from {rx_address}, not supported")
            return None

        self.count_test_received += 1

        if not is_response:  # this is a Command
            self._logger_debug(f"NL {self.si.address}: "
                                  f"Recevied Test command from {rx_address}")

            message_id = NetworkLayer.message_id + 1
            NetworkLayer.message_id = message_id

            # Create a Test Response
            test_cntl = ControlField(ControlField.U_FORMAT,
                                     command_encodings.TEST,
                                     poll_bit=rx_control.poll_bit)
            self._write_u_frame(message_id, test_cntl, self.si.address,
                                rx_message, 0, final=rx_control.poll_bit)
        else:
            self._logger_debug(f"NL {self.si.address}: "
                                  f"Recevied Test response from {rx_address}")
            # this is a Test Response message
            self._test_result_lock.acquire()
            try:
                self._test_result = (NetworkLayer.SUCCESS, rx_address, rx_message)
            finally:
                self._test_result_lock.release()

        return None

    def _receive_u_frame(self, rx_address, rx_control, rx_message, is_response):
        """
        5.5.3.4.2 Frame Reject (FRMR) response
        A primary/combined station receiving the FRMR response shall be
        responsible for initiating the appropriate mode setting or resetting
        corrective action by initializine one or both directions of
        transmission using the RSET, SNRM, SARM, SABM, SNRME, SARME, SABME,
        SM or DISC commands

        See 5.6.4 Command/response frame rejection

        :param rx_address:
        :param rx_control:
        :param rx_message:
        :return:
        """
        mode_setting_commands = self._get_mode_setting_commands()
        cmd = rx_control.modifier

        # seperate commands from responses
        addr = -1

        if not is_response:  # it is a command
            if cmd == command_encodings.DISC:
                self._logger_debug(f"NL {self.si.address}: received DISC")
                iff = self._receive_optional_information_subfields(rx_message)
                self._send_ua(rx_control.poll_bit)
                self.operational_mode = om.ADM
                if self.DISCONNECTED not in self.receive_not_ready_list:
                    self.receive_not_ready_list.append(self.DISCONNECTED)
                self.remote_ready_to_receive = False

                hdlcp = self._create_hdlc_parameters(self.si.starting_values)
                message_id = NetworkLayer.message_id + 1
                NetworkLayer.message_id = message_id
                self._outgoing_list_lock.acquire()
                try:
                    in_msg = (message_id, None, -1, hdlcp, 0,
                              NetworkLayer.UPDATE_SETTINGS, True)
                    self._outgoing_list.append(in_msg)
                finally:
                    self._outgoing_list_lock.release()

                if self.si.enabled_option_18:
                    if self.data_link_disconnect_callback:
                        self.data_link_disconnect_callback(iff)
                    else:
                        self.logger.error(f"NL {self.si.address}: option 18 "
                                          f"requires disconnect callback")
            elif cmd == command_encodings.RSET and self.si.enabled_option_11:
                if not self._receive_rset(rx_address, rx_control,
                                          rx_message, is_response):
                    return
            elif cmd == command_encodings.FRMR:
                self._receive_frmr(rx_address, rx_control, rx_message,
                                   is_response)
            elif cmd in mode_setting_commands:
                self._logger_debug(f"NL {self.si.address}: received "
                        f"mode setting command "
                        f"{command_encodings.to_string(cmd, is_response)}")

                self.count_sxxm_commands_received += 1

                iff = self._receive_optional_information_subfields(rx_message)
                if self.si.enabled_option_19:
                    if self.data_link_setup_callback:
                        self.data_link_setup_callback(iff)
                    else:
                        self.logger.error(f"NL {self.si.address}: option 19 "
                                          f"requires setup callback")
                elif self.si.enabled_option_1:
                    if self.xid_accepted:
                        iff = self.xid_accepted
                    elif self.xid_response:
                        iff = self.xid_response

                res = self._set_mode(rx_control.modifier, iff,
                                     rx_control.poll_bit)
                if res < 0:
                    self._logger_debug(
                            f"NL {self.si.address}: write UA failed")
                    return
            else:
                self._logger_debug(f"NL {self.si.address}: received u frame "
                        f"{rx_control.to_string(is_response)}, for address "
                        f"{rx_address} put into incoming_queue")
                self._incoming_list_lock.acquire()
                if len(self._incoming_list) >= self.si.window_size_rx:
                    # the receive window is full, can not accept the message
                    if self.logger:
                        self.logger.error(
                            f"NL {self.si.address}: not ready to receive U "
                            f"frame, incoming queue full, dropping message")
                    return

                self._incoming_list.append((addr, rx_control, rx_message))
                self._incoming_list_lock.release()

            return

        # received a response frame
        if rx_control.modifier == command_encodings.FRMR:
            self._receive_frmr(rx_address, rx_control, rx_message, is_response)
        elif rx_control.modifier == command_encodings.RD:
            self._logger_debug(f"NL {self.si.address}: received RD")
            if self.si.enabled_option_13:
                self.count_request_disconnect_received += 1
                # call the Request Disconnect callback
                if self.request_disconnect_callback(rx_address):
                    self.disconnect_data_link(rx_address, blocking=False)
            else:
                self._send_frmr(rx_address, rx_control,
                                control_undefined_flag=True)
        elif rx_control.modifier == command_encodings.UA:
            self._logger_debug(f"NL {self.si.address}: received UA")
            if self.si.enabled_option_11 and self._sent_reset:
                # 5.5.3.3.12 Reset (RSET) command
                # If the UA response is received correctly, the combined
                # station shall reset its send state variable to zero
                self._sent_reset = False
                self.v_r = 0

                # fix the send_sequence_number in frames waiting to be
                # re-transmitted
                self._logger_debug(f"NL {self.si.address}: resetting v_r")
            else:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: received UA frame, "
                                      f"put into NONE")
        else:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: received u frame "
                    f"{rx_control.to_string(is_response)}, for address "
                    f"{rx_address} put into NONE")
        return

    def _receive_u_frame_disconnected(self, rx_address, rx_control,
                                      rx_message, is_response):
        cmd = rx_control.modifier
        self._logger_debug(f"NL {self.si.address}: received "
                f"u frame {command_encodings.to_string(cmd, is_response)} "
                f"while in {self.operational_mode}")

        # 5.2.2.2 Asynchronous Disconnected Mode
        # In ADM, the station shall be disconnected from the data link
        # and shall not accept information in I command/response frame. It
        # may accept information in UI command/response frames.
        # It shall accept mode setting XID, UI, TEST and UP commands.
        # Mode setting commands, except DISC, shall be responded to with
        # a UA response.
        # 6.12.4.1.3 Procudure in disconnected mode
        # A combined station in ADM shall monitor received commands,
        # shall react to a SABM command, shall respond to a DISC command
        # with a DM response. It shall respond to other commands with the
        # P bit set to 1 with a DM response with the F bit set to 1.
        # Other commands with the P bit set to 0 shall be ignored
        mode_setting_commands = self._get_mode_setting_commands()

        # if a UA or DM response was received, stop retransmitting
        if (is_response and
                (cmd == command_encodings.UA or cmd == command_encodings.DM)):
            for kk in list(self._write_u_frame_timeouts.keys()):
                prev_frame = self._write_u_frame_timeouts[kk]
                p_tx_n, p_msg_id, p_dest, p_cntl, p_msg, p_final = prev_frame
                if p_cntl.format == ControlField.U_FORMAT:
                    self._logger_debug(
                            f"NL {self.si.address}: received response for "
                            f"message_id={p_msg_id}, cancel timeout")
                    del self._write_u_frame_timeouts[kk]

        if cmd in mode_setting_commands:
            self._logger_debug(f"NL {self.si.address}: disconnected received "
                f"mode setting command "
                f"{command_encodings.to_string(cmd, is_response)}")
            self.count_sxxm_commands_received += 1
            iff = self._receive_optional_information_subfields(rx_message)
            if self.si.enabled_option_1 and not iff and self.xid_accepted:
                iff = self.xid_accepted
                self.xid_accepted = None
                self._logger_debug(
                        f"NL {self.si.address}: setting xid_accepted to None")
            self._set_mode(rx_control.modifier, iff, rx_control.poll_bit)
        elif cmd == command_encodings.DISC:
            self._logger_debug(f"NL {self.si.address}: disconnected DISC")
            if self.si.enabled_option_18:
                if self.data_link_disconnect_callback:
                    iff = self._receive_optional_information_subfields(rx_message)
                    self.data_link_disconnect_callback(iff)
                else:
                    self.logger.error(f"NL {self.si.address}: option 18 requires "
                                      f"data link disconnect callback")
            self._send_dm(rx_control.poll_bit, hdlc_parameters_flag=True,
                          mode_and_modulus_flag=True)
        elif cmd == command_encodings.UI or (cmd == command_encodings.UIH and
                                             self.si.enabled_option_20):
            if self.si.enabled_option_4 or self.si.hdlc_class_name in [
                    cd.UCC, cd.BCC]:
                self._receive_u_frame(rx_address, rx_control, rx_message,
                                      is_response)
            else:
                self._send_frmr(rx_address, rx_control,
                                control_undefined_flag=True)
        elif cmd == command_encodings.XID and self.si.enabled_option_1:
            self._logger_debug(f"NL {self.si.address}: XID while in "
                                  f"disconnected mode")
        elif cmd == command_encodings.DM:
            if (self.sxxm_command_sent == command_encodings.SABME and
                    self.sxxm_command_received == command_encodings.SABM):
                # Note: not sure how to prioritize SM commands
                # immediately resend the SABME command
                self._logger_debug(f"NL {self.si.address}: "
                        f"re-sending "
                        f"{command_encodings.to_string(self.sxxm_command_sent, is_response)}")
                # set mode to initialization_mode
                self.operational_mode = om.IM
                # set next mode to disconnected
                self._next_operational_mode = self.si.operational_mode
                self._send_sxxm(self.si.operational_mode,
                                self._destination, 1,
                                self.sxxm_command_user_parameters,
                                self.sxxm_command_message)
        elif rx_control.poll_bit == 1 and not is_response:
            self._send_dm(pf=1)
        else:
            self._logger_debug(f"NL {self.si.address}: disconnected mode, "
                                  f"ignoring frame")
        return

    def _receive_u_frame_initialization(self, rx_address, rx_control,
                                        rx_message, is_response):
        cmd = rx_control.modifier

        # if it is a response ...
        if is_response:
            if cmd == command_encodings.UA:
                # good, done
                self._logger_debug(f"NL {self.si.address}: received UA, "
                        f"{rx_address},{rx_control.sstr(is_response)}")
                # discard old incoming frames
                self._incoming_list_lock.acquire()
                self._incoming_list = []
                self._incoming_list_lock.release()

                iff = None
                if self.si.enabled_option_18:
                    # Option 18 enables the information field in the UA and
                    # DM response and DISC command
                    iff = self._receive_optional_information_subfields(rx_message)
                if iff is None:
                    iff = self.sxxm_command_iff
                    self.sxxm_command_iff = None
                self._logger_debug(f"NL {self.si.address}: received UA, "
                                      f"iff={iff}")
                new_mode = self._next_operational_mode
                self._next_operational_mode = None
                if new_mode == self.si.operational_mode:
                    # transitioning to connected mode
                    self._set_mode(self.sxxm_command_sent, iff,
                                   rx_control.poll_bit, send_response=False)
                elif self._sent_disc:
                    self._sent_disc = False

                    # update the settings to starting default
                    hdlcp = self._create_hdlc_parameters(
                        self.si.starting_values)
                    message_id = NetworkLayer.message_id + 1
                    NetworkLayer.message_id = message_id
                    self._outgoing_list_lock.acquire()
                    try:
                        in_msg = (message_id, None, -1, hdlcp, 0,
                                  NetworkLayer.UPDATE_SETTINGS, True)
                        self._outgoing_list.append(in_msg)
                    finally:
                        self._outgoing_list_lock.release()

                    # transitioned to disconnected mode
                    if self.DISCONNECTED not in self.receive_not_ready_list:
                        self.receive_not_ready_list.append(self.DISCONNECTED)
                    self.remote_ready_to_receive = False
                    if self.si.enabled_option_18:
                        if self.data_link_disconnect_callback:
                            self.data_link_disconnect_callback(iff)
                        else:
                            self.logger.error(f"NL {self.si.address}: option 18 "
                                              f"requires disconnect callback")
                    # setting the new operational mode must be done after sending
                    # the _set_mode command otherwise a race condition may occur
                    # where the mode is set after an i frame is received which
                    # messes with the N(R)/N(S) values
                    self.operational_mode = new_mode
            elif cmd == command_encodings.DM:
                # remote disconnected
                self._logger_debug(f"NL {self.si.address}: received DM "
                                      f"response")
                if (self.sxxm_command_sent == command_encodings.SABME and
                        self.sxxm_command_received == command_encodings.SABM):
                    # note: unsure how to prioritize the SM commands
                    # immediately resend the SABME command
                    self._logger_debug(f"NL {self.si.address}: "
                            f"re-sending "
                            f"{command_encodings.to_string(self.sxxm_command_sent, is_response)}")
                    self._send_sxxm(self.si.operational_mode,
                                    self._destination, 1,
                                    self.sxxm_command_user_parameters,
                                    self.sxxm_command_message)
                else:
                    new_mode = om.ADM
                    self.operational_mode = new_mode
                    # self.sxxm_command_sent = None
                    # self.sxxm_command_received = None
                    # self.sxxm_command_user_parameters = b""
                    # self.sxxm_command_message = b""
                    self._next_operational_mode = None
                    if self.DISCONNECTED not in self.receive_not_ready_list:
                        self.receive_not_ready_list.append(self.DISCONNECTED)
                    # self.ready_to_receive = False
                    self.remote_ready_to_receive = False
                    if self.si.enabled_option_18:
                        # Option 18 enables the information field in the UA and
                        # DM response and DISC command
                        iff = self._receive_optional_information_subfields(rx_message)
                        if self.data_link_disconnect_callback:
                            self.data_link_disconnect_callback(iff)
                        else:
                            self.logger.error(f"NL {self.si.address}: option 18 "
                                              f"requires disconnect callback")
            elif cmd == command_encodings.FRMR:
                self.count_frmr_received += 1
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: "
                        f"discarding FRMR while in Initialization Mode")
            else:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: discarding "
                        f"unexpected response: "
                        f"{command_encodings.to_string(cmd, is_response)}")
                return

            # if a UA or DM response was received, stop retransmitting
            for kk in list(self._write_u_frame_timeouts.keys()):
                prev_frame = self._write_u_frame_timeouts[kk]
                p_tx_n, p_msg_id, p_dest, p_cntl, p_msg, p_final = prev_frame
                if p_cntl.format == ControlField.U_FORMAT:
                    self._logger_debug(
                            f"NL {self.si.address}: received response for "
                            f"message_id={p_msg_id}, cancel timeout")
                    del self._write_u_frame_timeouts[kk]

            # return now, the rest of the method is for commands
            return

        # else it is a command ...
        mode_setting_commands = self._get_mode_setting_commands()
        if cmd in mode_setting_commands:
            self.sxxm_command_received = cmd
            self.count_sxxm_commands_received += 1
            if self._next_operational_mode in [om.NDM, om.ADM, om.ADM]:
                # if transitioning to whichever disconnected mode is
                # appropriate for this node send DM response
                self._logger_debug(f"NL {self.si.address}: received "
                        f"{command_encodings.to_string(cmd, is_response)}, "
                        f"while disconnecting, sending DM")
                self._send_dm(rx_control.poll_bit,
                              hdlc_parameters_flag=True,
                              mode_and_modulus_flag=True,
                              msg=b"disconnecting")

            else:
                # 6.12.4.1.4 Simultaneous attempts to set mode (contention)
                # continue to wait for the UA or DM response
                self._logger_debug(f"NL {self.si.address}: received contention "
                        f"{command_encodings.to_string(cmd, is_response)}")
                if cmd == self.sxxm_command_sent:
                    if self.si.enabled_option_19:
                        iff = self._receive_optional_information_subfields(
                            rx_message)
                        if self.data_link_setup_callback:
                            self.data_link_setup_callback(iff)
                        elif self.logger:
                            self.logger.error(
                                f"NL {self.si.address}: option 19 requires "
                                f"data link setup callback")
                    res = self._send_ua(rx_control.poll_bit,
                                        hdlc_parameters_flag=True,
                                        mode_and_modulus_flag=True)
                    if res < 0:
                        self._logger_debug(
                                f"NL {self.si.address}: write UA failed")
                else:
                    self._logger_debug(f"NL {self.si.address}: received "
                            f"{command_encodings.to_string(cmd, is_response)}, "
                            f"sent {command_encodings.to_string(self.sxxm_command_sent, is_response)}")
                    self._send_dm(rx_control.poll_bit,
                                  hdlc_parameters_flag=True,
                                  mode_and_modulus_flag=True,
                                  msg=b"mode mismatch")
                    # add Disconnected to the receive not ready reasons
                    if self.DISCONNECTED not in self.receive_not_ready_list:
                        self.receive_not_ready_list.append(self.DISCONNECTED)
                    self.remote_ready_to_receive = False
                    if (self.sxxm_command_sent == command_encodings.SABME and
                            self.sxxm_command_received == command_encodings.SABM):
                        pass
                    else:
                        self.operational_mode = self.si.disconnected_mode
        elif cmd == command_encodings.DISC:
            self._logger_debug(f"NL {self.si.address}: disconnected received "
                               f"mode setting command "
                               f"NL {self.si.address}: received DISC")
            if self._next_operational_mode == self.si.disconnected_mode:
                # Example B.9.3.3
                self._send_ua(rx_control.poll_bit)
            else:
                # Example B.9.3.5
                self._send_dm(rx_control.poll_bit,
                              hdlc_parameters_flag=True,
                              mode_and_modulus_flag=True,
                              msg=b"disconnected")
                # received a DISC command, stop retransmitting SXXM
                for kk in list(self._write_u_frame_timeouts.keys()):
                    prev_frame = self._write_u_frame_timeouts[kk]
                    p_tx_n, p_msg_id, p_dest, p_cntl, p_msg, p_final = (
                        prev_frame)
                    if p_cntl.format == ControlField.U_FORMAT:
                        self._logger_debug(
                                f"NL {self.si.address}: received response for "
                                f"message_id={p_msg_id}, cancel timeout")
                        del self._write_u_frame_timeouts[kk]

            # no further action is required
            new_mode = self.si.disconnected_mode
            self.operational_mode = new_mode
            self._next_operational_mode = None
            if self.DISCONNECTED not in self.receive_not_ready_list:
                self.receive_not_ready_list.append(self.DISCONNECTED)
            # self.ready_to_receive = False
            self.remote_ready_to_receive = False
            if self.si.enabled_option_18:
                # Option 18 enables the information field in the UA and
                # DM response and DISC command
                iff = self._receive_optional_information_subfields(rx_message)
                if self.data_link_disconnect_callback:
                    self.data_link_disconnect_callback(iff)
                elif self.logger:
                    self.logger.error(f"NL {self.si.address}: option 18 requires "
                                      f"data link disconnect callback")
        else:
            # drop all other messages. Optional messages, such as TEST
            # and XID are handled by their options
            self._logger_debug(f"NL {self.si.address}: "
                f"received unexpected command: "
                f"{command_encodings.to_string(cmd, is_response)}")
            # continue, the remote end may be streaming UI/UIH data

        return

    def _receive_xid_frame(self, rx_address, rx_control, rx_message,
                            is_response):
        if not self.si.enabled_option_1:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"XID from {rx_address} is not supported")
            return

        self._logger_debug(f"NL {self.si.address}: XID received {rx_address},"
                              f"{rx_control.sstr(is_response)},"
                              f"{binascii.hexlify(rx_message)}")

        self.count_xid_received += 1

        # extract information
        iff = None
        index = 0
        if rx_message:
            iff = InformationField(self.si,
                format_identifier=InformationField.GENERAL_PURPOSE_XID_FI)
            index = iff.from_bytes(rx_message)
        if rx_message and not index:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: received XID "
                    f"message that failed to decode")
            return

        # identify the remote station's address
        if rx_address == AddressField.ALL_STATION_INT:
            # get the address from the information field
            rx_address = iff.get_address()
            if not rx_address:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: received XID "
                        f"message sent to ALL_STATIONS that is missing the "
                        f"AddressResolution subfield")
                return
            # 8.2.2 if the addresses are identical, the local address must be
            # modified, use the unique identifier to determine the new address.
            # if uid < remote uid then decrement local address
            # if uid > remote uid then increment local address
            # not in the spec, but if uid == remote uid then choose a new uid
            # and retry
            if rx_address == self.si.address:
                self._logger_debug(f"NL {self.si.address}: addresses match")
                rx_uid = iff.get_identifier()
                while rx_uid == self.si.unique_identifier:
                    self._logger_debug(f"NL {self.si.address}: unique "
                                          f"identifiers match")
                    self.si.unique_identifier = random.randint(1, 2 ** 32)
                    self.si.starting_values.unique_identifier = (
                        self.si.unique_identifier)
                    self.dll.si.unique_identifier = self.si.unique_identifier
                    self.dll.si.starting_values.unique_identifier = (
                        self.si.unique_identifier)
                self._logger_debug(f"NL {self.si.address}: set new unique "
                        f"identifiers={self.si.unique_identifier}")
                if self.si.unique_identifier < rx_uid:
                    self.address = self.si.address - 1
                else:  # self.si.unique_identifier > rx_uid
                    self.address = self.si.address + 1

        if self._xid_command_sent:
            if not is_response:
                # 7.3.2.3 collision of XID command frames
                # compare local unique id vs remote in the HDLC parameters subfield
                # If the local UID is greater than the remote then the local
                # station selects the operating parameters.
                # If the local UID is less than the remote, yield control
                # Doesn't specify what to do if they are equal, I guess they
                # assume unique identifiers are globally unique, but that's hard
                # to accomplish in practice
                self._logger_debug(
                        f"NL {self.si.address}: XID collision!")
                ruid = iff.get_identifier()
                if self.si.unique_identifier < ruid:
                    self._logger_debug(
                            f"NL {self.si.address}: yielding XID control to remote")
                    self._xid_command_sent = False
                    # send an XID response frame with no HDLC parameters
                    # assign a new message id
                    message_id = NetworkLayer.message_id + 1
                    NetworkLayer.message_id = message_id

                    # create the control character
                    xid_cntl = ControlField(ControlField.U_FORMAT,
                                            command_encodings.XID, poll_bit=0)

                    # convert the accepted_iff identification to bytes
                    info_bytes = self._create_xid_information(self.si.address,
                        include_hdlc_parameters=False)

                    self._write_u_frame(message_id, xid_cntl, self.si.address,
                                        info_bytes, 0,
                                        blocking=False, final=0)
                    return

        if is_response:
            self.xid_response = iff
            self._logger_debug(f"NL {self.si.address}: XID response set to "
                                  f"{self.xid_response}")
            if self.exchange_identification_response_callback:
                self.exchange_identification_response_callback(rx_address, iff)
            hdlcp = iff.get_hdlc_parameters()
            if hdlcp:
                message_id = NetworkLayer.message_id + 1
                NetworkLayer.message_id = message_id

                self._outgoing_list_lock.acquire()
                try:
                    in_msg = (message_id, None, 0, hdlcp, 0,
                              NetworkLayer.UPDATE_SETTINGS, None)
                    self._outgoing_list.append(in_msg)
                finally:
                    self._outgoing_list_lock.release()
            # there is no response to an XID response, so return
            return
        # else, it was an XID command frame

        # higher level decides how to handle the iff information
        accepted_iff = None
        if self.exchange_identification_callback:
            accepted_iff = self.exchange_identification_callback(rx_address,
                                                                 iff)
            self.xid_accepted = accepted_iff
            self._logger_debug(
                    f"NL {self.si.address}: setting xid_accepted to "
                    f"{self.xid_accepted}")

        if not accepted_iff:
            # the station is not responding to the XID command, so return
            self._logger_debug(f"NL {self.si.address}: XID not accepted, "
                                  f"no response")
            return
        # else, the station is sending an XID response

        # assign a new message id
        message_id = NetworkLayer.message_id + 1
        NetworkLayer.message_id = message_id

        # create the control character
        xid_cntl = ControlField(ControlField.U_FORMAT,
                                command_encodings.XID, poll_bit=0)

        # convert the accepted_iff identification to bytes
        info_bytes = accepted_iff.to_bytes()

        self._write_u_frame(message_id, xid_cntl, self.si.address, info_bytes, 0,
                            blocking=False, final=0)
        return

    def _remove_acked_frames(self, rx_address, rx_control):
        if ((self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                self.si.enabled_option_3_3) and rx_control.format ==
                ControlField.S_FORMAT and
                rx_control.supervisor_function == se.SREJ
                and rx_control.poll_bit == 0):
            # 5.5.2.4 ... if the P/F bit in the SREJ is set to zero, then the
            # N(R) in the control field does not indicate acknowledgement of
            # i frames
            return True  # because there were no errors

        rx_n_r = rx_control.receive_sequence_number
        tmp_v_s = self._next_v_s()  # self.v_s

        self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                f"({self._last_received_n_r}, {tmp_v_s})")

        accpt_rng = self._get_sn_range(self._last_received_n_r, tmp_v_s)

        self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                f"({self._last_received_n_r}, {tmp_v_s})={accpt_rng}")

        if rx_n_r != self._next_v_s() and rx_n_r not in accpt_rng:
            # this is a duplicate of the last received message
            if self.logger:
                self.logger.error(f"NL {self.si.address}: received duplicate "
                    f"N(R) sequence number {rx_n_r}, expected {accpt_rng}")
            self.count_duplicate_sequence_number += 1
            # 5.5.3.4.2 Frame reject (FRMR) response
            # c) upon receipt of an invalid N(R) which identifies an i frame
            # which has been previously ACK'd or an i frame that is not the
            # next sequence number ...
            # After sending the FRMR response, the station shall stop
            # transmitting i frames if the FRMR was caused by an invalid N(R)
            self._send_frmr(rx_address, rx_control, invalid_n_r_flag=True)
            self.remote_ready_to_receive = False
            return False

        # this acknowledges all sequence numbers less than rx_sn
        l_n_r = self._last_received_n_r
        if l_n_r == -1:
            sn_ack_list = list(range(0, rx_n_r))
            self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                                  f"1 sn_ack_list={sn_ack_list}")
        elif l_n_r == rx_n_r:
            sn_ack_list = list()
            self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                                  f"2 sn_ack_list={sn_ack_list}")
        elif l_n_r < rx_n_r:
            sn_ack_list = list(range(l_n_r, rx_n_r))
            self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                                  f"3 sn_ack_list={sn_ack_list}")
        else:  # rx_sn < l_n_r
            sn_ack_list = list(range(l_n_r, self.sn_mod))
            sn_ack_list += list(range(0, rx_n_r))
            self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                                  f"4 sn_ack_list={sn_ack_list}")

        del_message_id_list = []
        self._last_sent_message_id_lock.acquire()
        for ii in sn_ack_list:
            message_id, send_result = self._v_s_message_id.get(ii, (-1, -1))
            if message_id >= 0:
                self._logger_debug(f"NL {self.si.address}: "
                        f"message_id={message_id}, removing V(S)={ii}")
                self._last_sent_message_id.append((message_id, send_result))
                del self._v_s_message_id[ii]
                del_message_id_list.append(message_id)
            else:
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: no V(S)={ii}")
        self._last_sent_message_id_lock.release()

        if del_message_id_list:
            for msg_id in del_message_id_list:
                for kk in list(self._write_i_frame_timeouts.keys()):
                    prev_i_frame = self._write_i_frame_timeouts[kk]
                    p_tx_n, p_msg_id, p_dest, p_cntl, p_msg, p_final = prev_i_frame
                    if msg_id == p_msg_id:
                        if self.logger:
                            p_n_s = p_cntl.send_sequence_number
                            self._logger_debug(f"NL {self.si.address}: ACK received for "
                                f"message_id={p_msg_id}, N(S)={p_n_s}")
                        del self._write_i_frame_timeouts[kk]

        if self.logger:
            remaining = len(self._write_i_frame_timeouts)
            rl = list(self._write_i_frame_timeouts.values())
            self._logger_debug(f"NL {self.si.address}: remove_acked_frames "
                              f"{remaining} waiting for ACK: {rl}")

        self._last_received_n_r = rx_n_r
        return True

    def _reset_link_state(self):
        self._logger_debug(f"NL {self.si.address}: resetting link state")
        self._last_sent_message_id_lock.acquire()
        self._last_sent_message_id = list()
        self._last_sent_message_id_lock.release()

        self.receive_not_ready_list = []

        self._outgoing_s_message = None
        self._v_s_message_id = dict()
        self._write_i_frame_timeouts = dict()
        self._write_u_frame_timeouts = dict()
        self._timeout_recovery_in_progress = False
        self._timeout_recovery_probe_sent = False
        self._timeout_recovery_result = None
        self.v_s = -1
        self._last_received_n_r = -1
        self._stop_i_frames_invalid_n_r = False
        self._checkpoint_n_r = -1
        self._checkpoint_n_s = -1
        self._last_transmission = (-1, None, 0, b"", -1, None)
        self.v_r = 0
        self._have_pf_bit = True
        self._have_pf_bit_time = None
        self._have_remote_pf_bit = False
        self._sent_disc = False

        if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2
                or self.si.enabled_option_3_3):
            self._sent_selective_reject = False
            self._sent_selective_reject_time = None
            self._srej_n_r_list = []
            self._srej_sent_n_r_list = []
            self._srej_n_r_sent_since_p_bit = []
            self._reject_received = False
            self._reject_last_n_r = -1
            self._hold_incoming_messages = dict()
            self._last_srej_control = None
            self._last_srej_hold_list = []
            self._last_srej_v_r = -1

        if self.si.enabled_option_11:
            self._sent_reset = False

        if self.si.enabled_option_12:
            # test_result = result, address, information
            self._test_result = (NetworkLayer.IN_PROGRESS, -1, b"")
            self._test_timeout = None

        return

    def _retransmission_in_progress(self):
        res = False
        self._outgoing_list_lock.acquire()
        for out_info in self._outgoing_list:
            tx_attempt = out_info[4]
            if tx_attempt > 0:
                res = True
                break
        self._outgoing_list_lock.release()
        return res

    def _send_disc(self, destination, pf=1, msg=b""):
        """

        :param destination:
        :param pf:
        :param msg: 5.5.3.1.4 Table 9 - User Data allowed in DISC
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Disconnect (DISC) command")

        # send any waiting S messages first
        self._send_s_message_waiting()

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.DISC, poll_bit=pf)

        information = b""
        if self.si.enabled_option_18:
            # DISC allowed only User Data
            info = self._create_optional_information_subfields(msg=msg)
            information = info.to_bytes()

        res = self._write(control, destination, information)
        if res >= 0:
            self._sent_disc = True
        return res

    def _send_dm(self, pf=1, hdlc_parameters_flag=False,
                 mode_and_modulus_flag=False, user_parameters=b"", msg=b""):
        """

        :param pf:
        :param hdlc_parameters_flag:
        :param mode_and_modulus_flag:
        :param user_parameters:
        :param msg: 5.5.3.1.4 Table 9 - User Data allowed in DM
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Disconnected Mode (DM) response")

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.DM, poll_bit=pf)

        information = b""
        if self.si.enabled_option_18:
            info = self._create_optional_information_subfields(
                hdlc_parameters_flag=hdlc_parameters_flag,
                mode_and_modulus_flag=mode_and_modulus_flag,
                user_parameters=user_parameters, msg=msg)
            information = info.to_bytes()

        return self._write(control, self.si.address, information, blocking=False)

    def _send_frmr(self, rx_address, rx_control, control_undefined_flag=0,
                   invalid_information_flag=0,
                   information_size_exceeded_flag=0, invalid_n_r_flag=0):
        """
        5.6.4 Command/response frame rejection

        A command/response rejection exception condition shall be established
        upon the receipt of an error-free frame which contains an undefined
        or not implemented command/response in the control field, an invalid
        frame format, an invalid N(R) or an information field which exceeds
        the maximum information field length for the receiving station.

        At a primary station, this exception condition shall be subject to
        recovery/resolution at a higher layer. In the case of an invalid
        N(R), recovery shall include, at the least the issuance of a mode
        setting command.

        :param rx_address:
        :param rx_control:
        :param control_undefined_flag:
        :param invalid_information_flag:
        :param information_size_exceeded_flag:
        :param invalid_n_r_flag:
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Frame Reject (FRMR) response")

        is_response = True
        if rx_address in self.all_addresses:
            is_response = False

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.FRMR,
                               poll_bit=rx_control.poll_bit)
        frmr_info = FrameRejectInformation(self.si,
            rx_control, self._next_v_s(), self.v_r, is_response,
            control_undefined_flag, invalid_information_flag,
            information_size_exceeded_flag, invalid_n_r_flag)
        frmr_bytes = frmr_info.to_bytes()

        res = self._write(control, self.si.address, frmr_bytes)
        if res < 0:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: unable to write FRMR")
            return res

        self.count_frmr_written += 1

        # 5.5.3.4.2 Frame Reject (FRMR) response
        # After sending a FRMR reponse, the station:
        # a) shall stop transmitting i frames if the frame reject exception
        # was caused by an invalid N(R)
        if invalid_n_r_flag:
            self._stop_i_frames_invalid_n_r = True
            if self.logger:
                self.logger.error(f"NL {self.si.address}: "
                    f"FRMR invalid N(R) stop transmitting i frames")

        return res

    def _send_rd(self, pf=1, blocking=False):
        """

        :param pf:
        :param blocking:
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Request Disconnect (RD) response")

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.RD, poll_bit=pf)

        return self._write(control, self.si.address, b"", blocking=blocking)

    def _send_rset(self, pf=1, blocking=False):
        """
        6.15.11 Option 11 - One-way Reset

        The one-way reset provides a mechanism for initiating the reset
        of the logical data link for one direction of information transfer in
        the balanced mode of operation without affecting the logical data link
        for the other direction of information transfer.

        The combined station initiates a reset of the logical data link relative
        to its I frame transmission by sending a RSET command frame. The remote
        station acknowledges the RSET command frame by returning a UA response
        frame.

        The RSET sender resets the send state variable and the UA sender resets
        the receive state variable. The retransmission counter is reset at the
        RSET sender. The UA response indicates any busy condition that existed at
        the UA sender has been cleared, also any frame reject (FRMR) condition
        has been cleared.

        :param pf:
        :param blocking:
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Reset (RSET) command")

        self.count_rset_written += 1

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.RSET, poll_bit=pf)

        res = self._write(control, self._destination, b"", blocking=blocking)
        if res < 0:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: unable to send RSET")

        self._sent_reset = True
        return res

    def _send_s_message_waiting(self):
        """
        Sends the S message waiting in the variable _outgoing_s_message
        """
        # if we are testing and allowed another outgoing write
        if (self.test_enabled.is_set() and
                self.test_outgoing_allowed <= self.count_commands):
            return

        self._outgoing_s_message_lock.acquire()
        try:
            # if no S message is waiting, done. Easy peasy
            if not self._outgoing_s_message:
                return

            destination, s_cntl, information, is_response = (
                self._outgoing_s_message)
            self._outgoing_s_message = None

            # don't send a duplicate S message
            if self._last_outgoing_s_message:
                ld, lcntl, li, lr = self._last_outgoing_s_message
                if (ld == destination and
                        lcntl.supervisor_function == s_cntl.supervisor_function and
                        lcntl.receive_sequence_number == s_cntl.receive_sequence_number and
                        lcntl.poll_bit == s_cntl.poll_bit and
                        li == information and lr == is_response):
                    self._logger_debug(f"NL {self.si.address}: "
                                          f"duplicate S message, not sending")
                    return

            if (self.si.enabled_option_3_1 and self._sent_selective_reject and
                    self._sent_selective_reject_time is None):
                # 5.6.2.3.1 _sent_selective_reject_time is used to perceive if a
                # time-out by checkpoint retransmission will be initiated by the
                # remote station
                self._sent_selective_reject_time = datetime.datetime.now()

            frames = self._frame.build_frame(destination, s_cntl, information,
                frame_format=self.dll.using_frame_format)
            if len(frames) != 1:  # something is very wrong
                if self.logger:
                    self.logger.error(f"NL {self.si.address}: "
                                      f"generated multiple s frames")
                self.error_build_frame_incorrect_count += 1
                return
            frame = frames[0]

            msg_str = self._create_record_message(destination, s_cntl,
                                                  frame, is_response)
            if self.logger and msg_str:
                self._logger_debug(f"NL {self.si.address}: {msg_str}")

            self.dll.write(0, frame, msg_str, blocking=False)

            self._last_outgoing_s_message = (destination, s_cntl,
                                             information, is_response)
            # if this transmission matched the last transmission, increment
            # the counter
            _, lt_cntl, lt_dest, lt_msg, lt_cnt, _ = self._last_transmission
            if (lt_dest == destination and
                    lt_cntl.supervisor_function == s_cntl.supervisor_function and
                    lt_cntl.receive_sequence_number == s_cntl.receive_sequence_number and
                    lt_cntl.poll_bit == s_cntl.poll_bit and
                    lt_msg == information):
                self._last_transmission = (0, s_cntl, destination,
                                           information, lt_cnt+1, False)
            else:
                self._last_transmission = (0, s_cntl, destination,
                                           information, 0, False)

            if self.logger:
                self.logger.debug(f"NL {self.si.address}: "
                    f"last_transmission count={self._last_transmission[4]}")

            # if this s message contains a poll bit, start the P bit timer
            if s_cntl.poll_bit and not is_response:
                self._have_pf_bit = False
                self._have_pf_bit_time = datetime.datetime.now()
        finally:
            self._outgoing_s_message_lock.release()

        self._last_i_frame_ack_count = self.count_i_frames_received
        self.count_s_frames_written += 1
        self.count_outgoing += 1
        self.count_commands += 1
        sf = s_cntl.supervisor_function
        self._last_srej_control = None
        if sf == se.RR:
            self.count_receive_ready_written += 1
        elif sf == se.RNR:
            self.count_receive_not_ready_written += 1
        elif sf == se.REJ:
            self.count_reject_written += 1
        elif sf == se.SREJ:
            self.count_selective_reject_written += 1
            self._last_srej_control = s_cntl

        # self._logger_debug(f"NL {self.si.address}: "
        #         f"_send_s_message_waiting incrementing count_commands="
        #         f"{self.count_commands}")
        return

    def _send_sxxm(self, mode, destination, pf=1, user_parameters=b"",
                   msg=b""):
        """
        The hdlc_parameters_flag, user_parameters and msg are only included
        in the SXXM frame if Option 19 is in use.

        :param mode:
        :param destination:
        :param pf:
        :param user_parameters:
        :param msg: 5.5.3.1.4 Table 9 - User Data allowed in SXXM
        :return:
        """
        if (self.si.enabled_option_17 or self.si.enabled_option_10_2 or
                self.si.enabled_option_10_3):
            cmd = command_encodings.SM
            if self.si.enabled_option_10_2:
                ControlField.sequence_number_length_octets = 4
            elif self.si.enabled_option_10_3:
                ControlField.sequence_number_length_octets = 8
        elif (self.si.enabled_option_10_1 and
              self.prefer_extended_sequence_numbers):
            ControlField.sequence_number_length_octets = 2
            if mode == om.ABM:
                cmd = command_encodings.SABME
            elif mode == om.ARM:
                cmd = command_encodings.SARME
            elif mode == om.NRM:
                cmd = command_encodings.SNRME
            else:
                return self.FAILED
        else:
            # ControlField.sequence_number_length_octets stays the default
            # value of 1
            if mode == om.ABM:
                cmd = command_encodings.SABM
            elif mode == om.ARM:
                cmd = command_encodings.SARM
            elif mode == om.NRM:
                cmd = command_encodings.SNRM
            else:
                return self.FAILED

        if self.logger:
            cmd_name = mode
            if (self.si.enabled_option_17 or self.si.enabled_option_10_2 or
                    self.si.enabled_option_10_3):
                cmd_name = "Mode"
            elif self.si.enabled_option_10_1:
                cmd_name = f"{mode} Extended"

            is_response = False
            if destination in self.all_addresses:
                is_response = True

            cmd_str = command_encodings.to_string(cmd, is_response)
            self._logger_debug(f"NL {self.si.address}: writing "
                              f"Set {cmd_name} ({cmd_str}) command")

        self.count_sxxm_commands_written += 1

        control = ControlField(ControlField.U_FORMAT, cmd, poll_bit=pf)

        info = None
        information = b""
        if cmd == command_encodings.SM:
            info = self._create_optional_information_subfields(
                mode_and_modulus_flag=True,
                hdlc_parameters_flag=True,
                user_parameters=user_parameters, msg=msg)
        elif self.si.enabled_option_19:
            info = self._create_optional_information_subfields(
                hdlc_parameters_flag=True,
                user_parameters=user_parameters, msg=msg)

        if info:
            self._logger_debug(
                    f"NL {self.si.address}: including info={info}")
            information = info.to_bytes()

        self.sxxm_command_sent = cmd
        self.sxxm_command_user_parameters = user_parameters
        self.sxxm_command_message = msg
        self.sxxm_command_iff = info

        res = self._write(control, destination, information, blocking=False)
        return res

    def _send_ua(self, pf=1, hdlc_parameters_flag=False,
                 mode_and_modulus_flag=False, user_parameters=b"", msg=b""):
        """

        :param pf:
        :param hdlc_parameters_flag:
        :param mode_and_modulus_flag:
        :param user_parameters:
        :param msg: 5.5.3.1.4 Table 9 - User Data allowed in UA
        :return:
        """
        self._logger_debug(f"NL {self.si.address}: sending "
                              f"Unnumbered Acknowledgement (UA) response")

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.UA, poll_bit=pf)

        information = b""
        if self.si.enabled_option_18:
            info = self._create_optional_information_subfields(
                hdlc_parameters_flag=hdlc_parameters_flag,
                mode_and_modulus_flag=mode_and_modulus_flag,
                user_parameters=user_parameters, msg=msg)
            information = info.to_bytes()

        return self._write(control, self.si.address, information, blocking=False)

    def _set_mode(self, cmd, iff, pf, send_response=True):
        self._logger_debug(f"NL {self.si.address}: "
                              f"_set_mode called")

        # set the number of octets in the sequence number
        ControlField.sequence_number_length_octets = 1
        # reset option 10, set the correct values depending upon the cmd/iff
        self.si.enabled_option_10 = True
        self.si.enabled_option_10_1 = False
        self.si.enabled_option_10_2 = False
        self.si.enabled_option_10_3 = False
        if cmd in [command_encodings.SABME, command_encodings.SARME,
                   command_encodings.SNRME]:
            ControlField.sequence_number_length_octets = 2
            self.si.enabled_option_10 = False
            self.si.enabled_option_10_1 = True
        elif cmd == command_encodings.SM:
            mam = iff.get_mode_and_modulus()
            if mam.mod_2147483648:
                ControlField.sequence_number_length_octets = 8
                self.si.enabled_option_10 = False
                self.si.enabled_option_10_3 = True
            elif mam.mod_32768:
                ControlField.sequence_number_length_octets = 4
                self.si.enabled_option_10 = False
                self.si.enabled_option_10_2 = True
            elif mam.mod_128:
                ControlField.sequence_number_length_octets = 2
                self.si.enabled_option_10 = False
                self.si.enabled_option_10_1 = True

        self._logger_debug(f"NL {self.si.address}: "
                              f"sequence_number_length_octets="
                              f"{ControlField.sequence_number_length_octets}")

        # set the operational mode to the correct value based upon the
        # command
        new_mode = None
        set_mode_failed = False
        if cmd in [command_encodings.SABM, command_encodings.SABME]:
            new_mode = om.ABM
        elif cmd in [command_encodings.SARM, command_encodings.SARME]:
            new_mode = om.ARM
        elif cmd in [command_encodings.SNRM, command_encodings.SNRME]:
            new_mode = om.NRM
        elif cmd == command_encodings.SM:
            mam = iff.get_mode_and_modulus()
            if mam.nrm:
                new_mode = om.NRM
            elif mam.arm:
                new_mode = om.ARM
            elif mam.abm:
                new_mode = om.ABM
            else:
                set_mode_failed = True
                self._logger_debug(f"NL {self.si.address}: "
                        f"cmd is SM but operational_mode not NRM, ARM or ABM")
        elif cmd == command_encodings.SIM:
            new_mode = self.si.operational_mode
            set_mode_failed = False
            send_response = False
        else:
            set_mode_failed = True
            self._logger_debug(f"NL {self.si.address}: "
                                  f"cmd is something else, {cmd}")

        if self.operational_mode != om.IM:
            self._reset_link_state()

        if set_mode_failed or new_mode is None:
            res = self._send_dm(pf, hdlc_parameters_flag=True,
                                mode_and_modulus_flag=True)
            if self.DISCONNECTED not in self.receive_not_ready_list:
                self.receive_not_ready_list.append(self.DISCONNECTED)
            # self.ready_to_receive = False
            self.remote_ready_to_receive = False
            self.operational_mode = self.si.disconnected_mode
        else:
            if self.si.enabled_option_19:
                if self.data_link_setup_callback:
                    self.data_link_setup_callback(iff)
                elif self.logger:
                    self.logger.error(f"NL {self.si.address}: option 19 requires "
                                      f"data link setup callback")
            try:
                self.receive_not_ready_list.remove(self.DISCONNECTED)
            except ValueError:
                pass
            # self.ready_to_receive = True
            self.remote_ready_to_receive = True

            if iff:
                hdlcp = iff.get_hdlc_parameters()
                if hdlcp:
                    message_id = NetworkLayer.message_id + 1
                    NetworkLayer.message_id = message_id

                    self._outgoing_list_lock.acquire()
                    try:
                        in_msg = (message_id, None, 0, hdlcp, 0,
                                  NetworkLayer.UPDATE_SETTINGS, None)
                        self._outgoing_list.append(in_msg)
                    finally:
                        self._outgoing_list_lock.release()

            res = 1
            if send_response:
                res = self._send_ua(pf, hdlc_parameters_flag=True,
                                    mode_and_modulus_flag=True)
            self._logger_debug(f"NL {self.si.address}: "
                                  f"res={res}, iff={iff}")
            if res >= 0:
                if not self.si.use_operational_mode(new_mode):
                    if self.logger:
                        self.logger.error(f"NL {self.si.address}: "
                            f"failed to set operational mode: {new_mode}")
                self.operational_mode = new_mode

        return res

    def _set_s_frame_p_bit(self, control, force_p_bit):
        if control.format != ControlField.S_FORMAT:
            return AddressField.NO_STATION_INT

        if self.si.hdlc_class_name in [cd.UNC, cd.UAC]:
            return self._p_bit_sent_unblanced(control, force_p_bit)

        has_option_3_2_or_3_3 = False
        if self.si.enabled_option_3_2 or self.si.enabled_option_3_3:
            has_option_3_2_or_3_3 = True

        now = datetime.datetime.now()

        address = self.si.address

        if control.supervisor_function in [se.RR, se.RNR, se.REJ]:
            if self._outgoing_s_message:
                dst, cnt, inf, isr = self._outgoing_s_message
            else:
                dst = None
                cnt = None

            # if there is already an outgoing S message and it is
            # returning the F-bit, do not change it
            if cnt and cnt.poll_bit and dst == self.si.address:
                self._logger_debug(f"NL {self.si.address}: "
                                      f"Set poll bit - previous S frame copied")
                control.poll_bit = 1
            elif self._have_remote_pf_bit:
                self._logger_debug(f"NL {self.si.address}: "
                                      f"Set poll bit - Remote sent")
                control.poll_bit = 1
                self._have_remote_pf_bit = False
            elif (self._have_pf_bit and not has_option_3_2_or_3_3 and
                  self._destination != AddressField.NO_STATION_INT and
                  control.supervisor_function != se.RNR):
                control.poll_bit = 1
                address = self._destination
                self._have_pf_bit = False
                # self._have_pf_bit_time = now
                self._checkpoint_n_r = self._last_received_n_r
                self._checkpoint_n_r = -1
                self._checkpoint_n_s = self.v_s
                self._logger_debug(f"NL {self.si.address}: "
                                      f"Set poll bit - sent, "
                                      f"checkpoint N(R)={self._checkpoint_n_r}")
            elif (force_p_bit and has_option_3_2_or_3_3 and
                  self._destination != AddressField.NO_STATION_INT):
                self._logger_debug(f"NL {self.si.address}: "
                        f"Set poll bit - sent, due to Time-out recovery")
                control.poll_bit = 1
                address = self._destination
                self._have_pf_bit = False
                # self._have_pf_bit_time = now
            else:
                self._logger_debug(f"NL {self.si.address}: "
                                      f"Set poll bit - not sent")
                control.poll_bit = 0
        else:  # SREJ
            if self._have_remote_pf_bit:
                # self._logger_debug(f"NL {self.si.address}: SREJ "
                #         f"Remote Poll bit sent")
                control.poll_bit = 1
                self._have_remote_pf_bit = False
            elif force_p_bit:
                # self._logger_debug(f"NL {self.si.address}: SREJ Poll "
                #         f"bit sent, due to Time-out recovery")
                control.poll_bit = 1
                address = self._destination
                self._have_pf_bit = False
                # self._have_pf_bit_time = now
            else:
                control.poll_bit = 0

        return address

    def _testing_wait_for_allow(self):
        """
        This method is used during testing to control the timing of incoming
        and outgoing messages.

        If testing is enabled (test_enabled is set) then this method waits
        until the number of allowed incoming or outgoing messages exceeds the
        number sent or received. While waiting for a change in the allowed
        variables it sets the test_blocked event.

        Waits for:
          test_incoming_allowed > count_incoming
          test_outgoing_allowed > count_commands

        :return:
        """
        test_write_blocked_once = True

        while self.test_enabled.is_set() and not self.do_stop.is_set():
            self.test_blocked.set()
            # check if the test can read the next message(s)
            self.test_lock.acquire()

            if (self.test_incoming_allowed > self.count_incoming or
                    self.test_outgoing_allowed > self.count_commands):
                if self.test_incoming_allowed > self.count_incoming:
                    self._logger_debug(f"NL {self.si.address}: "
                            f"unblocked, incoming allowed "
                            f"{self.test_incoming_allowed} > {self.count_incoming}")
                if self.test_outgoing_allowed > self.count_commands:
                    self._logger_debug(f"NL {self.si.address}: "
                            f"unblocked, outgoing allowed "
                            f"{self.test_outgoing_allowed} > {self.count_commands}")
                self.test_lock.release()
                break  # out of while loop

            # allow main loop processing if the next message is FLUSH or
            # UPDATE_SETTINGS command
            self._outgoing_list_lock.acquire()
            try:
                if self._outgoing_list:
                    out_info = self._outgoing_list[0]
                    cmd = out_info[5]
                    if cmd in [NetworkLayer.FLUSH,
                               NetworkLayer.UPDATE_SETTINGS]:
                        self.test_outgoing_allowed += 1
            finally:
                self._outgoing_list_lock.release()

            self.test_lock.release()
            
            if test_write_blocked_once:
                self._logger_debug(f"NL {self.si.address}: blocked")
                test_write_blocked_once = False
            time.sleep(0.01)
            continue
        self.test_blocked.clear()
        return

    def _update_hdlc_parameters(self, hdlcp):
        self._logger_debug(f"NL {self.si.address}: updating system settings")
        self.si.maximum_information_field_len_rx = (
            hdlcp.max_information_field_len_rx)
        self.si.maximum_information_field_len_tx = (
            hdlcp.max_information_field_len_tx)
        self.si.window_size_rx = hdlcp.window_size_rx
        self.si.window_size_tx = hdlcp.window_size_tx
        self.si.ack_timer_ms = hdlcp.ack_timer_ms
        self.si.retransmission_attempts = hdlcp.retransmission_attempts
        self.si.reply_delay_ms = hdlcp.reply_delay_ms
        # not using port numbers
        self.si.number_of_protected_bits = hdlcp.number_of_protected_bits

        if hdlcp.hdlc_optional_functions_list:
            params = hdlcp.hdlc_optional_functions_list[0]
            opts = params.get_optional_functions()
            self.si.options = [opts]
            self.si.enabled_option_2 = params.rej
            self.si.enabled_option_3 = params.srej_single
            self.si.enabled_option_3_1 = params.srej_multiple
            self.si.enabled_option_3_2 = params.srej_multiple_span_list
            self.si.enabled_option_4 = params.ui
            self.si.enabled_option_5 = params.sim_rim
            self.si.enabled_option_6 = params.up
            self.si.enabled_option_7 = params.extended_address
            self.si.enabled_option_8 = params.delete_resp
            self.si.enabled_option_9 = params.delete_cmd
            self.si.enabled_option_10 = params.mod_8
            self.si.enabled_option_10_1 = params.mod_128
            self.si.enabled_option_10_2 = params.mod_32k
            self.si.enabled_option_10_3 = params.mod_2m
            self.si.enabled_option_11 = params.rset
            self.si.enabled_option_12 = params.test
            self.si.enabled_option_13 = params.rd
            self.si.enabled_option_14 = params.fcs_16
            self.si.enabled_option_14_1 = params.fcs_32
            self.si.enabled_option_14_2 = params.fcs_8
            self.si.enabled_option_15 = params.synchronous_transmission
            self.si.enabled_option_15_1 = params.start_stop_basic
            self.si.enabled_option_15_2 = params.start_stop_flow_control
            self.si.enabled_option_15_3 = params.start_stop_control_character
            self.si.enabled_option_16 = params.seven_bit_data_path
            self.si.enabled_option_17 = params.set_mode
            self.si.enabled_option_18 = params.ua_dm_disc
            self.si.enabled_option_19 = params.sabm_snrm_sarm_sabme_snrme_sarme
            self.si.enabled_option_20 = params.uih
            self.si.enabled_option_21 = params.multiple_address_fields
            self.si.enabled_option_22 = params.frame_format_field
            self.si.enabled_option_23 = params.segmentation
            self.si.enabled_option_24 = params.inhibit_insertion
            self.si.enabled_option_25 = params.start_stop_timeout
            self.si.enabled_option_26 = params.hcs

        if self.si.enabled_option_14_2:
            hdlc_frame.HdlcFrame.MINIMUM_MSG_LENGTH = 3  # 1 address, 1 control, 1 FCS-8
        elif self.si.enabled_option_14:
            hdlc_frame.HdlcFrame.MINIMUM_MSG_LENGTH = 4
        elif self.si.enabled_option_14_1:
            hdlc_frame.HdlcFrame.MINIMUM_MSG_LENGTH = 6  # 1 address, 1 control, 4 FCS-32

        return True

    def _write(self, control, destination, msg, blocking=False, final=None):
        message_id = NetworkLayer.message_id + 1

        # check the outgoing message buffer has a free space
        self._outgoing_list_lock.acquire()
        try:
            have_cnt = len(self._outgoing_list) + len(self._write_i_frame_timeouts)
            max_cnt = self.si.window_size_tx
            if have_cnt <= max_cnt:
                in_msg = (message_id, control, destination, msg, 0,
                          NetworkLayer.WRITE, final)
                if (self._stop_i_frames_invalid_n_r and control.format ==
                        ControlField.U_FORMAT):
                    # if the message is a u frame, insert it before any i
                    # frames because they are blocked from going out and this
                    # u frame could be the UA response to the RSET
                    msg_inserted = False
                    for idx in range(len(self._outgoing_list)):
                        res = self._outgoing_list[idx]
                        cntl = res[1]
                        if cntl.format == ControlField.I_FORMAT:
                            self._outgoing_list.insert(idx, in_msg)
                            msg_inserted = True
                            break
                    if not msg_inserted:
                        # if the message wasn't inserted, add it to the end
                        self._outgoing_list.append(in_msg)
                else:
                    # append it to the end
                    self._outgoing_list.append(in_msg)
            else:
                if self.logger:
                    frame_str = msg
                    if not frame_str:
                        frame_str = ""
                    else:
                        try:
                            if len(msg) < 14:
                                frame_str = (f': "{msg[:14].decode()}" '
                                             f'{binascii.hexlify(msg[:14])}')
                            else:
                                frame_str = (f': "{msg[:14].decode()}..." '
                                             f'{binascii.hexlify(msg[:14])}')
                        except UnicodeDecodeError:
                            frame_str = f": {binascii.hexlify(msg[:14])}..."
                    self.logger.error(f"NL {self.si.address}: "
                                      f"outgoing buffer full, {have_cnt} not "
                                      f"<= {max_cnt}, dropping {frame_str}")
                self.error_buffer_full_count += 1
                return self.BUFFER_FULL
        finally:
            self._outgoing_list_lock.release()

        # don't increment message_id until the message is in the list
        NetworkLayer.message_id = message_id

        if self.logger:
            frame_str = msg
            if not frame_str:
                frame_str = ""
            else:
                try:
                    if len(msg) < 14:
                        frame_str = (f': "{msg[:14].decode()}" '
                                     f'{binascii.hexlify(msg[:14])}')
                    else:
                        frame_str = (f': "{msg[:14].decode()}..." '
                                     f'{binascii.hexlify(msg[:14])}')
                except UnicodeDecodeError:
                    frame_str = f": {binascii.hexlify(msg[:14])}..."
            self._logger_debug(f"NL {self.si.address}: write message_id="
                              f"{message_id} put into outgoing{frame_str}")

        write_res = len(msg)
        if blocking:
            msg_logged = False
            write_res = self.FAILED
            msg_sent = False
            while not msg_sent and not self.do_stop.is_set():

                self._last_sent_message_id_lock.acquire()
                try:
                    for ii in range(len(self._last_sent_message_id)):
                        last_id, write_res = self._last_sent_message_id[ii]
                        if last_id == message_id:
                            del self._last_sent_message_id[ii]
                            msg_sent = True
                            break  # out of: for ii in range(...)
                finally:
                    self._last_sent_message_id_lock.release()

                time.sleep(0.001)
                if self.logger and not msg_logged:
                    msg_logged = True
                    self._logger_debug(f"NL {self.si.address}: write waiting "
                                      f"for ACK for message_id="
                                      f"{message_id}")

                # if no message and blocking, check if the link is still up
                if self.operational_mode in [om.IM, om.ADM, om.NDM]:
                    self._logger_debug(
                        f"NL {self.si.address}: link is down")
                    return write_res

        if write_res == self.FAILED:
            if self.logger:
                self.logger.error(f"NL {self.si.address}: message_id="
                                  f"{message_id} write failed")
            self.error_write_failed_count += 1

        return write_res

    def _write_i_frame(self, message_id, control, destination, msg,
                       tx_attempt, final):

        if self.si.enabled_option_8 and destination in self.all_addresses:
            # Option 8 deletes I response
            # if the destination is one of this node's addresses the i
            # frame is being sent as a response
            self._last_sent_message_id_lock.acquire()
            try:
                self._last_sent_message_id.append((message_id,
                                                   self.PROTOCOL_OPTION_ERROR))
            finally:
                self._last_sent_message_id_lock.release()
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: Option 8 does not allow I frame "
                    f"responses, dropping outgoing I frame")
            self.error_dropped_i_frame_response_count += 1
            return

        if self.si.enabled_option_9 and destination not in self.all_addresses:
            # Option 9 deletes I command
            # if the destination is not one of this node's addresses the i
            # frame is being sent as a command
            self._last_sent_message_id_lock.acquire()
            try:
                self._last_sent_message_id.append((message_id,
                                                   self.PROTOCOL_OPTION_ERROR))
            finally:
                self._last_sent_message_id_lock.release()
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: Option 9 does not allow I frame "
                    f"commands, dropping outgoing I frame")
            self.error_dropped_i_frame_command_count += 1
            return

        if self._destination == AddressField.NO_STATION_INT:
            self._destination = destination

        next_v_s_match = ((self._last_received_n_r + self.sn_mod - 1) %
                          self.sn_mod)
        if tx_attempt == 0 and self._next_v_s() == next_v_s_match:
            # make sure there is a V(S) available, if there is not,
            # put the message back in the outgoing_list
            self._outgoing_list_lock.acquire()
            try:
                in_msg = (message_id, control, destination, msg, tx_attempt,
                          NetworkLayer.WRITE, final)
                self._outgoing_list.insert(0, in_msg)
            finally:
                self._outgoing_list_lock.release()
            self.error_sequence_number_not_available_count += 1
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: message_id={message_id} "
                    f"sequence number not available")
            # if using SREJ and there is an outstanding srej_sent_n_r_list,
            # then send another SREJ with the P/F bit set
            if ((self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                    self.si.enabled_option_3_3) and self._srej_sent_n_r_list):
                self._write_s_frame_n_s_failure(poll_bit=1)
            else:
                self._write_s_frame(se.RR, self.v_r)
                self._send_s_message_waiting()
            return

        if tx_attempt == 0:
            # first time transmitting, increment the sequence number
            self.v_s = self._next_v_s()
            # first time transmitting, set the sequence numbers
            control.send_sequence_number = self.v_s
        # else, retransmission, do not change the send sequence number
        control.receive_sequence_number = self.v_r

        if (tx_attempt > 0 and final and
                self._outgoing_list_contains_final_i_frame()):
            # if this is a retransmission and there is another final message
            # queued up, do not make this one final
            final = False
            self._logger_debug(
                    f"NL {self.si.address}: taking back final flag")

        destination = self._p_bit_sent(control, final)
        if destination == self.si.address:
            is_response = True
        else:
            is_response = False

        send_result = len(msg)
        if self.remote_ready_to_receive:
            # build the frames - more than one if segmentation is used
            frames = self._frame.build_frame(destination, control, msg,
                frame_format=self.dll.using_frame_format)
            for ii in range(len(frames)):
                frame = frames[ii]
                if ii == 0:
                    msg_str = self._create_record_message(destination,
                        control, frame, is_response)
                else:
                    msg_str = self._create_record_message(destination,
                        "", frame, is_response)
                if self.logger:
                    try:
                        if len(msg) > 14:
                            frame_str = f': "{msg[:14].decode()}..."'
                        else:
                            frame_str = f': "{msg.decode()}"'
                    except UnicodeDecodeError:
                        frame_str = f': {binascii.hexlify(msg[:7])}'
                    send_str = ""
                    if tx_attempt > 0:
                        send_str = "re-"
                    self._logger_debug(f"NL {self.si.address}: "
                                      f"{send_str}sending i frame {message_id}"
                                      f"-{ii}, {destination},"
                                      f"{control.sstr(is_response)},"
                                      f" {control.to_string(is_response)}"
                                      f"{frame_str}")
                    if msg_str:
                        self._logger_debug(f"NL {self.si.address}: {msg_str}")
                res = self.dll.write(message_id, frame, msg_str, blocking=False)
                if res < 0:
                    send_result = res
                    # something is wrong, don't bother sending the
                    # remaining frames
                    break
                self.count_i_frames_written += 1

            self._last_transmission = (message_id, control, destination, msg,
                                       tx_attempt, final)
            if send_result < 0:
                self.error_write_failed_count += 1
                if self.logger:
                    self.logger.error(
                        f"NL {self.si.address}: message_id={message_id} "
                        f"i frame write failed")
            else:
                self.count_commands += 1
                self.count_outgoing += 1

                # the message was sent, check if the outgoing s message
                # duplicates this i frames N(R)
                if self._outgoing_s_message:
                    _, ctl, _, _ = self._outgoing_s_message
                    if (ctl.supervisor_function == se.RR and
                            control.receive_sequence_number):
                        # cancel the s message
                        self._outgoing_s_message = None
                        self._logger_debug(f"NL {self.si.address}: "
                                              f"canceling last s message")

                if control.poll_bit and not is_response:
                    self._have_pf_bit_time = datetime.datetime.now()

            # self._logger_debug(f"NL {self.si.address}: run write_i_frame "
            #                   f"incrementing count_commands="
            #                   f"{self.count_commands}")
        else:
            # else the remote is not ready to receive
            # fall through and queue up the message, it will be transmitted 
            # with the remote transitions to RR
            pass

        # record the V(S) to message_id, send_result
        if self.v_s not in self._v_s_message_id:
            self._v_s_message_id[self.v_s] = message_id, send_result
        else:
            # already exists, delete previous timeout time and reset it
            for kk in list(self._write_i_frame_timeouts.keys()):
                _, msgid, _, _, _, _ = self._write_i_frame_timeouts[kk]
                if msgid == message_id:
                    del self._write_i_frame_timeouts[kk]

        # clear last outgoing s message because so duplicate s message is
        # sent if there is other activity in between s messages
        self._last_outgoing_s_message = None

        # there will be an ACK, record the timeout time
        timeout_time = datetime.datetime.now() + datetime.timedelta(
            seconds=self.si.ack_timer_ms / 1000.0)
        if self.si.class_of_procedures[0][1] == dsr.SECONDARY:
            # secondary doubles timeout
            timeout_time = datetime.datetime.now() + datetime.timedelta(
                seconds=self.si.ack_timer_ms / 1000.0*2)
        self._write_i_frame_timeouts[timeout_time] = (
            tx_attempt, message_id, destination, control, msg, final)
        return

    def _write_u_frame(self, message_id, control, destination, msg,
                       tx_attempt, blocking=False, final=None):
        if control.modifier in self._get_mode_setting_commands():
            # flush out any s frames before entering IM
            self._send_s_message_waiting()
            # reset link state variable
            self._reset_link_state()
            # set mode to initialization_mode
            self.operational_mode = om.IM
            # set next mode to disconnected
            self._next_operational_mode = self.si.operational_mode
        elif control.modifier == command_encodings.DISC:
            # flush out any s frames before Disconnecting
            self._send_s_message_waiting()
            # set mode to initialization_mode
            self.operational_mode = om.IM
            # set next mode to disconnected
            self._next_operational_mode = self.si.disconnected_mode

        force_fcs_16 = False
        if (self.operational_mode == self.si.disconnected_mode and
                control.modifier == command_encodings.XID and
                self.si.enabled_option_14):
            # 7.4 FCS negotiation rules, use FCS-16 during XID negotiation
            # (assuming it is enabled on this station)
            force_fcs_16 = True

        send_result = len(msg)
        frames = []
        try:
            frames = self._frame.build_frame(destination, control, msg,
                force_fcs_16, frame_format=self.dll.using_frame_format)
        except ValueError as ex:
            send_result = self.MESSAGE_TOO_LONG
            self._logger_debug(f"NL {self.si.address}: message too long: {ex}")
        except AssertionError as ex:
            send_result = self.FAILED
            self._logger_debug(f"NL {self.si.address}: AssertionError in "
                                  f"_write_u_frame: {ex}")
        except Exception as ex:
            self._logger_debug(f"NL {self.si.address}: Exception in "
                                  f"_write_u_frame: {ex}")
            send_result = self.FAILED

        is_response = False
        if destination in self.all_addresses:
            is_response = True

        for ii in range(len(frames)):
            frame = frames[ii]
            if self.logger:
                frame_str = msg
                if not frame_str or ii > 0:
                    frame_str = f" {binascii.hexlify(frame)}"
                else:
                    try:
                        frame_str = (f': "{frame_str[:14].decode()}..." '
                                     f'{binascii.hexlify(frame[:14])}')
                    except UnicodeDecodeError:
                        frame_str = f": {binascii.hexlify(frame[:7])}..."
                send_str = "sending"
                if tx_attempt > 0:
                    send_str = "re-sending"
                self._logger_debug(f"NL {self.si.address}: "
                    f"{send_str} u frame {message_id}-{ii}, {destination},"
                    f"{control.sstr(is_response)}, "
                    f"{control.to_string(is_response)}{frame_str}, "
                    f"{len(frame)} bytes")
            if ii == 0:
                msg_str = self._create_record_message(destination, control,
                                                      frame, is_response)
            else:
                msg_str = self._create_record_message(destination, "",
                                                      frame, is_response)
            if self.logger and msg_str:
                self._logger_debug(f"NL {self.si.address}: {msg_str}")

            res = self.dll.write(message_id, frame, msg_str, blocking)
            if res < 0:
                send_result = res
                # something is wrong, don't bother sending the remaining frames
                break
            self.count_u_frames_written += 1

        self._last_sent_message_id_lock.acquire()
        try:
            self._last_sent_message_id.append((message_id, send_result))
        finally:
            self._last_sent_message_id_lock.release()

        if send_result < 0:
            self.error_write_failed_count += 1
            if self.logger:
                self.logger.error(
                    f"NL {self.si.address}: message_id={message_id} "
                    f"u frame write failed")
            return False

        self.count_commands += 1
        self.count_outgoing += 1

        # the DISC and SXXM messages start a timeout
        start_to_cmds = [
            command_encodings.DISC, command_encodings.SM,
            command_encodings.SABM, command_encodings.SABME,
            command_encodings.SARM, command_encodings.SARME,
            command_encodings.SNRM, command_encodings.SNRME,
        ]
        if not is_response and control.modifier in start_to_cmds:
            # there will be a response, record the timeout time
            timeout_time = datetime.datetime.now() + datetime.timedelta(
                seconds=self.si.ack_timer_ms / 1000.0)
            self._write_u_frame_timeouts[timeout_time] = (
                tx_attempt, message_id, destination, control, msg, final)

        return True

    def _write_s_frame(self, sf, v_r, information=b"", force_poll_bit=None):
        # send a RR or RNR frame and ACK the I frame by setting N(R) to V(R)
        s_cntl = ControlField(ControlField.S_FORMAT,
                              receive_sequence_number=v_r,
                              supervisor_function=sf)

        destination = self._set_s_frame_p_bit(s_cntl, force_poll_bit)
        if destination == self.si.address:
            is_response = True
        else:
            is_response = False

        if self._outgoing_s_message:
            dst, cnt, inf, isr = self._outgoing_s_message
            if cnt.poll_bit and not s_cntl.poll_bit:
                # if there already is an S message ready to send and it's P bit
                # is set, set the P bit of its replacement
                s_cntl.poll_bit = 1
                self._logger_debug(f"NL {self.si.address}: changing s frame "
                        f"to {dst},{s_cntl.sstr(isr)}")
                destination = dst
                is_response = isr

        # don't send a duplicate S message
        if self._last_outgoing_s_message:
            ld, lcntl, li, lr = self._last_outgoing_s_message
            if (ld == destination and lcntl.supervisor_function == sf and
                    lcntl.receive_sequence_number == v_r and
                    lcntl.poll_bit == s_cntl.poll_bit and
                    li == information and lr == is_response):
                self._logger_debug(f"NL {self.si.address}: "
                        f"duplicate S message, not sending")
                return

        if self.logger:
            info_str = ""
            if information:
                srf = SelectiveRejectField(self.si)
                srf.from_bytes(information)
                info_str = f",{srf}"
            self._logger_debug(f"NL {self.si.address}: write s frame "
                f"{destination},{s_cntl.sstr(is_response)}{info_str}")
        self._outgoing_s_message = (destination, s_cntl,
                                    information, is_response)
        return

    def _write_s_frame_n_s_failure(self, poll_bit):
        information = b""
        missing_v_r = self.v_r
        force_p_bit = poll_bit

        if self.ready_to_receive:
            if (self.si.enabled_option_3_1 or self.si.enabled_option_3_2 or
                    self.si.enabled_option_3_3):
                if self.si.enabled_option_3_1:
                    # Option 3.1 is SREJ for a single frame, request the oldest
                    # missing N(R)
                    sf = se.SREJ
                    all_list = [missing_v_r]
                    if (self._have_pf_bit and
                            self.si.class_of_procedures[0][1] == dsr.PRIMARY):
                        # needed for B.5.3.2
                        force_p_bit = True
                else:
                    # Option 3.2/3.3 can send multiple values
                    sf = se.SREJ
                    hld_v_r_list = sorted(self._hold_incoming_messages.keys())
                    self._logger_debug(f"NL {self.si.address}: "
                            f"hld_v_r_list={hld_v_r_list}")
                    if hld_v_r_list:
                        if hld_v_r_list[0] < self.v_r:
                            # sequence number wrap
                            all_list = [xx for xx in range(self.v_r, self.sn_mod) if
                                        xx not in hld_v_r_list]
                            if not poll_bit:
                                _tmpl = sorted([xx for xx in hld_v_r_list if xx < self.v_r])
                                all_list += [xx for xx in range(0, _tmpl[-1]) if
                                             xx not in hld_v_r_list]
                                # 5.5.2.4 pg 36, last paragraph
                                # the lowest value will be in the N(R) in the control
                                # field, but it does not indicate ACK of all previous i
                                # frames due to sequence number wrap
                            else:
                                # then include just the missing SREJ of the oldest
                                # missing N(R) and those greater than it
                                pass
                        else:
                            all_list = [xx for xx in range(self.v_r, hld_v_r_list[-1])
                                        if xx not in hld_v_r_list]
                    else:
                        all_list = []
                all_list_original = sorted(all_list)
                all_list = sorted(all_list)
                self._logger_debug(f"NL {self.si.address}: "
                        f"all_list={all_list}, _srej_sent_n_r_list="
                        f"{self._srej_sent_n_r_list}")
                # don't re-send sequence numbers already sent
                for already_sent in self._srej_sent_n_r_list:
                    try:
                        idx = all_list.index(already_sent)
                        del all_list[idx]
                    except ValueError:
                        pass
                self._srej_sent_n_r_list += all_list
                if self.logger:
                    if self._last_srej_control:
                        self._logger_debug(f"NL {self.si.address}: "
                            f"_srej_sent_n_r_list={self._srej_sent_n_r_list}, "
                            f"all_list={all_list}, _last_srej_control="
                            f"{self._last_srej_control.to_string()}")
                    else:
                        self._logger_debug(f"NL {self.si.address}: "
                            f"_srej_sent_n_r_list={self._srej_sent_n_r_list}, "
                            f"all_list={all_list}")
                if (self._srej_sent_n_r_list and not all_list and
                        self._last_srej_control and
                        self._last_srej_control.poll_bit == 0 and
                        poll_bit):
                    # if this SREJ message contains the same N(R) and Info as
                    # the last sent SREJ, and the last one did not have the F
                    # bit set, then resend with the F bit set.
                    all_list = self._srej_sent_n_r_list
                    self._logger_debug(f"NL {self.si.address}: "
                            f"all N(R) already sent, resending {all_list}"
                            f" with F=1")
                elif (self._srej_sent_n_r_list and not all_list and
                        self._last_srej_control and
                        self._last_srej_control.poll_bit == 1 and
                        poll_bit):
                    # if this SREJ message contains the same N(R) and Info as
                    # the last sent SREJ, then resend with the F bit set.
                    # clear the last s message so this one doesn't get
                    # flagged as a duplicate
                    self._last_outgoing_s_message = None
                    all_list = self._srej_sent_n_r_list
                    self._logger_debug(f"NL {self.si.address}: "
                            f"all N(R) already sent, resending {all_list}"
                            f" with F=1")
                elif (self._srej_sent_n_r_list and not all_list and
                        self._srej_sent_n_r_list == all_list_original):
                    self._logger_debug(f"NL {self.si.address}: "
                                          f"all N(R) already sent")
                    return
                # elif not list_changed:
                elif not all_list:
                    all_list = all_list_original
                    self._logger_debug(f"NL {self.si.address}: "
                                          f"Reset all_list={all_list}")
                if all_list:
                    missing_v_r = all_list[0]  # lowest value in control field
                    srf = SelectiveRejectField(self.si, all_list[1:])
                    information = srf.to_bytes()
                    self._sent_selective_reject = True
                else:
                    sf = se.RR
            elif self.si.enabled_option_2:
                # reject is in progress, do not send a second REJ
                if self._sent_reject:
                    self._logger_debug(f"NL {self.si.address}: "
                                          f"Reject in progress")
                    return
                else:
                    sf = se.REJ
                    self._sent_reject = True
                    self._logger_debug(f"NL {self.si.address}: "
                                          f"Reject started")
            else:
                sf = se.RR
                if not poll_bit and self._have_pf_bit:
                    force_p_bit = True
        else:
            sf = se.RNR

        self._logger_debug(
                f"NL {self.si.address}: check sequence numbers "
                f"failed, missing_v_r={missing_v_r}, "
                f"information={binascii.hexlify(information)}, "
                f"force_p_bit={force_p_bit}")
        if self.si.enabled_option_3_2 or self.si.enabled_option_3_3:
            self._logger_debug(f"NL {self.si.address}: "
                    f"_srej_sent_n_r_list={self._srej_sent_n_r_list}")

        self._write_s_frame(sf, missing_v_r, information, force_p_bit)
        return

    pass
