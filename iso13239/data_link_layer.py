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
import crccheck
import datetime
import queue
import threading
import time

from iso13239 import command_encodings
from iso13239 import data_communications as dc
from iso13239 import operational_mode as om
from iso13239 import system_information
from iso13239.address_field import AddressField
from iso13239.control_field import ControlField
from iso13239.frame_format import FrameFormat
from iso13239.hdlc_frame import HdlcFrame


class DataLinkLayer(threading.Thread):

    ERROR = -1
    FAILED = 0
    SUCCESS = 1
    IN_PROGRESS = 2

    # used to send commands to the DLL
    WRITE = 3
    FLUSH = 4
    UPDATE_SETTINGS = 5

    ABORT_SEQUENCE = [0x7d, 0x7e]

    def __init__(self, serial_port, do_stop, system_info, logger,
                 record_filename=""):
        super(DataLinkLayer, self).__init__()
        self.serial_port = serial_port
        self.do_stop = do_stop
        self.si = copy.copy(system_info)
        self.logger = logger
        self.record_filename = record_filename
        self._record_filename_lock = threading.Lock()

        # the network layer must set the selected frame format when specified
        # in the mode setting commands
        self.using_frame_format = FrameFormat.UNKNOWN
        if (self.si.support_frame_format_only and
                len(self.si.supported_frame_format_types_list) == 1):
            self.using_frame_format = self.si.supported_frame_format_types_list[0]

        self.hdlc_frame = HdlcFrame(self.si, self.logger)

        self.running = threading.Event()
        self.busy_writing = threading.Event()
        self.error = threading.Event()
        self._data_link_updated = threading.Event()

        # counters
        self.count_aborts = 0
        self.count_frames_received = 0

        # error counts
        self.error_idle_data_link_timeout_count = 0
        self.error_fcs_verification_failure_count = [0] * FrameFormat.MAX
        self.error_hcs_verification_failure_count = [0] * FrameFormat.MAX
        self.error_message_aborted_count = [0] * FrameFormat.MAX
        self.error_illegal_frame_format_count = [0] * FrameFormat.MAX
        self.error_invalid_frame_length_count = [0] * FrameFormat.MAX

        # calculate buffer size
        self.address_size = 1  # modify for multiple address fields and
        # extended addressing
        self.control_size = 1  # modify for extended control field
        self.frame_format_size = 0  # modify for frame format type
        self.hcs_size = 0  # modify for hcs
        self.fcs_size = 2  # modify for alternate fcs

        self._control_queue = queue.Queue()
        self._recv_list_lock = threading.Lock()
        self._recv_list = []

        self._send_list_lock = threading.Lock()
        self._send_list = list()

        # variable related to receiving messages
        self._incoming_bytes = [bytearray()] * FrameFormat.MAX
        self._escape_next_byte = [False] * FrameFormat.MAX
        self._reading_incoming_message = [False] * FrameFormat.MAX
        self._idle_data_link_start_time = datetime.datetime.now()
        self._previous_segments = bytearray()

        # used to request aborting the current message transmission
        self._do_abort = threading.Event()
        self._abort_success = False

        # used by option 22
        self._message_length = [0] * FrameFormat.MAX

        # used by option 26:
        self.message_verified = [False] * FrameFormat.MAX
        self.verification_passed = [None] * FrameFormat.MAX
        self.crc8_func = None

        return

    def abort_message(self):
        self._abort_success = False
        self._do_abort.set()
        while not self.do_stop.is_set() and self._do_abort.is_set():
            time.sleep(0.001)
        return self._abort_success

    def busy_reading(self):
        for ii in range(FrameFormat.MAX):
            if len(self._incoming_bytes[ii]) > 1:
                return True
        return False

    def flush(self, do_flush=None):
        if do_flush is None:
            do_flush = threading.Event()
        do_flush.clear()

        self._send_list_lock.acquire()
        try:
            self._send_list.append((DataLinkLayer.FLUSH, -1, do_flush, ""))
        finally:
            self._send_list_lock.release()

        while not do_flush.is_set() and not self.do_stop.is_set():
            time.sleep(0.001)
        if self.do_stop.is_set():
            return False
        return True

    def get_incoming_message_size(self):
        return len(self._incoming_bytes[self.using_frame_format])

    def run(self) -> None:
        self.running.set()
        try:
            while not self.do_stop.is_set():
                # continuously read incoming serial port data
                self._read_byte()

                if (self.si.class_of_procedures[0][2] ==
                        dc.TWO_WAY_ALTERNATE and self.busy_reading()):
                    # if TWA and busy reading an incoming message, do not
                    # check for outgoing messages, read until the end
                    continue

                # continuously check for outgoing messages
                self._send_list_lock.acquire()
                cmd = None
                msg = None
                msg_id = -1
                if len(self._send_list) > 0:
                    cmd, msg_id, msg, msg_str = self._send_list[0]
                    del self._send_list[0]
                    self.busy_writing.set()
                    # be sure to read_byte() before each write() because the
                    # write may block causing a deadlock if using the virtual
                    # serial port.
                self._send_list_lock.release()

                if cmd is None:
                    if self._do_abort.is_set():
                        if self.logger:
                            self.logger.debug(f"DLL {self.si.address}: "
                                f"no command, but do_abort is set")
                        # requested abort of last message sent, request
                        # the serial port to clear its outbound buffer
                        # and send the abort sequence
                        self.count_aborts += 1
                        self._abort_success = False
                        # Do not call reset_output_buffer()
                        # because it causes the input buffer to also be
                        # reset, when using rs232 serial ports (probably
                        # driver dependant)
                        # self.serial_port.port.reset_output_buffer()
                        self._do_abort.clear()
                        for abrtii in self.ABORT_SEQUENCE:
                            self._read_byte()
                            self.serial_port.write(abrtii)
                    time.sleep(0.001)
                    # this continue sends back to the top of run(), the code
                    # below is entered when a message is actively being
                    # transmitted, which could be a long time (relatively)
                    self.busy_writing.clear()
                    continue
                elif cmd == DataLinkLayer.FLUSH:
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                                          f"received flush command")
                    # if flushing, the msg is a threading.Event
                    self.serial_port.flush()
                    msg.set()  # set the event to signal complete
                    self.busy_writing.clear()
                    continue
                elif cmd == DataLinkLayer.UPDATE_SETTINGS:
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                                          f"received update settings command")
                    self._update_hdlc_parameters(msg, msg_id)
                    if self.logger:
                        self.logger.debug(
                            f"DLL {self.si.address}: updated {self.si}")
                    self.busy_writing.clear()
                    self._data_link_updated.set()
                    continue
                elif cmd == DataLinkLayer.WRITE:
                    # fall through to the rest of the loop
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                            f"received write command for message_id={msg_id}")
                    pass

                if self.do_stop.is_set():
                    break

                if msg:
                    if msg_id >= 0:  # msg_id -1 is for sending raw data
                        # write the Opening Flag
                        self._read_byte()
                        self.serial_port.write(HdlcFrame.FLAG_INT)
                        # testing_last_byte_time = datetime.datetime.now()
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                                          f"start writing message_id="
                                          f"{msg_id}, {len(msg)} bytes")

                    for iib in msg:
                        if self.do_stop.is_set():
                            break
                        if self._do_abort.is_set():
                            self.count_aborts += 1
                            self._abort_success = True
                            # Do not call reset_output_buffer()
                            # because it causes the input buffer to also be
                            # reset, when using rs232 serial ports (probably
                            # driver dependant)
                            # self.serial_port.port.reset_output_buffer()
                            self._do_abort.clear()
                            for abrtii in self.ABORT_SEQUENCE:
                                self._read_byte()
                                self.serial_port.write(abrtii)
                            if self.logger:
                                self.logger.debug(f"DLL {self.si.address}: "
                                    f"aborted message_id={msg_id}")
                            break
                        # Perform byte stuffing for Control-octet transparency
                        # 4.3.2.2 Control-octet transparency
                        ii = iib
                        if not self.si.enabled_option_24:
                            # not using option 24 - Inhibits octet insertion
                            # as a transparency mechanism
                            send_control = False
                            if (ii == HdlcFrame.FLAG_INT or
                                    ii == HdlcFrame.CONTROL_OCTET_INT):
                                send_control = True
                            if self.si.enabled_option_15_2 and ii in \
                                    HdlcFrame.FLOW_CONTROL_TRANSPARENCY_INT:
                                send_control = True
                            if (self.si.enabled_option_15_3 and
                                    (ii in
                                     HdlcFrame.CONTROL_CHARACTER_TRANSPARENCY_INT or
                                    (ii &
                                     HdlcFrame.CONTROL_CHARACTER_MASK_INT == 0))):
                                send_control = True
                            if send_control:
                                self._read_byte()
                                self.serial_port.write(
                                    HdlcFrame.CONTROL_OCTET_INT)
                                # if self.logger:
                                #     self.logger.debug(f"DLL {self.si.address}:"
                                #                       f" sending 0x{ii:x}")
                                ii = ii ^ HdlcFrame.SIXTH_BIT_INT
                                # if self.logger:
                                #     self.logger.debug(f"DLL {self.si.address}:"
                                #                       f" escaped to 0x{ii:x}")
                        self._read_byte()
                        self.serial_port.write(ii)
                        if (self.si.class_of_procedures[0][2] ==
                                dc.TWO_WAY_ALTERNATE):
                            # incoming messages are lost if we are writing
                            for _ff in range(FrameFormat.UNKNOWN,
                                             FrameFormat.MAX):
                                self._reset_read(_ff)

                    # msg_id -1 is for sending rawdata
                    if msg_id >= 0 and not self.do_stop.is_set():
                        # write the Closing Flag
                        self._read_byte()
                        self.serial_port.write(HdlcFrame.FLAG_INT)
                    self.busy_writing.clear()
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                                          f"done writing message_id="
                                          f"{msg_id}, {len(msg)} bytes")
                    if msg_id != 0 and not self.do_stop.is_set():
                        self._control_queue.put(msg_id)
        finally:
            self.running.clear()

        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: is exiting")

    def read(self, blocking=True):
        addr = []
        cntl = None
        info = bytearray()
        arrival_time = None
        while not self.do_stop.is_set():
            self._recv_list_lock.acquire()
            try:
                if len(self._recv_list) > 0:
                    addr, cntl, info, arrival_time = self._recv_list[0]
                    del self._recv_list[0]
                    break
            finally:
                self._recv_list_lock.release()

            if not blocking:
                break

            time.sleep(0.001)
        return addr, cntl, info, arrival_time

    def reset(self):
        self._recv_list_lock.acquire()
        try:
            self._recv_list = []
        finally:
            self._recv_list_lock.release()
        return

    def send_list_size(self):
        self._send_list_lock.acquire()
        try:
            size = len(self._send_list)
        finally:
            self._send_list_lock.release()
        return size

    def update_hdlc_parameters(self, hdlc_parameters, set_to_starting):
        self._data_link_updated.clear()
        self._send_list_lock.acquire()
        try:
            self._send_list.append((DataLinkLayer.UPDATE_SETTINGS,
                                    set_to_starting,
                                    hdlc_parameters, ""))
        finally:
            self._send_list_lock.release()
        # wait for the data link to be updated before returning. This is
        # needed by the Network Layer (NL) to ensure the data link is ready for
        # the new parameters before the NL. If we do not wait
        # there is a race condition between the NL and DLL which has caused
        # lost messages
        while (not self._data_link_updated.is_set() and
               not self.do_stop.is_set()):
            time.sleep(0.01)
        return True

    def write(self, msg_id, message_bytes, msg_str="", blocking=True):
        if self.si.enabled_option_16:
            send_bytes = self._pack_seven_bit_frame(message_bytes)
        else:
            send_bytes = message_bytes

        if msg_str:
            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: {msg_str}")
            if self.record_filename:
                now = datetime.datetime.now()
                line = f"{now:%F %T.%f}\t{msg_str}\n"
                self._record_filename_lock.acquire()
                with open(self.record_filename, "a") as fd:
                    fd.write(line)
                    fd.flush()
                self._record_filename_lock.release()

        self._send_list_lock.acquire()
        try:
            self._send_list.append((DataLinkLayer.WRITE, msg_id, send_bytes,
                                    msg_str))
        finally:
            self._send_list_lock.release()

        if blocking:
            # if blocking wait for the serial_interface to signal the message
            # has been sent
            while not self.do_stop.is_set():
                try:
                    control_msg_id = self._control_queue.get_nowait()
                except queue.Empty:
                    continue
                if msg_id == control_msg_id:
                    return len(message_bytes)

        # do_stop is set it's unknown if the message was sent
        if self.do_stop.is_set():
            return -1

        return len(message_bytes)

    def _pack_seven_bit_frame(self, in_frame):
        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: SBDPT packing original message: {in_frame}")

        new_frame = bytearray()

        final_octet = 0
        for idx in range(len(in_frame)):
            final_octet = final_octet << 1
            ii = in_frame[idx]
            if ii & 0x80:
                final_octet |= 0x01
                ii = ii & 0x7f
            new_frame.append(ii)

            # after every 7 bytes, insert the final_octet
            if len(new_frame) % 8 == 7:
                new_frame.append(final_octet)
                final_octet = 0

        # if the final length is not a multiple of 8 then the final octet
        # still needs to be added
        if len(new_frame) % 8 != 0:
            new_frame.append(final_octet)

        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: SBDPT packed message: {new_frame}")

        return new_frame

    def _process_incoming_message(self, frame_format, in_frame):
        if self.si.enabled_option_16:
            new_frame = self._unpack_seven_bit_frame(in_frame)
            if not new_frame:
                # reset state variables for incoming messages
                self._reset_read(frame_format)
                return False
        else:
            new_frame = in_frame

        address, control, information = self.hdlc_frame.check_frame(
            frame_format, new_frame)

        # reset state variables for incoming messages
        self._reset_read(frame_format)

        # Check for frame check error
        if control.format == ControlField.E_FORMAT:
            self.error_fcs_verification_failure_count[frame_format] += 1
            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: "
                                  f"dropping message due to parse failure")
            return False

        # check for the No-station address, do nothing if it is
        if AddressField.NO_STATION_INT in address:
            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: "
                                  f"dropping message due to NO STATION address")
            return False

        # check if this is a message segment
        if (self.si.enabled_option_22 and self.si.enabled_option_23 and
                frame_format >= 0):

            ff = FrameFormat(using_segmentation=self.si.enabled_option_23)
            ffres = ff.from_bytes(new_frame)
            if not ffres:
                if self.logger:
                    self.logger.debug(f"DLL {self.si.address}: "
                        f"failed to parse FrameFormat")
                return False

            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: {ff}")
            if ff.message_segment:
                # if this is part of a segmented message, add its information
                # to previous segments information and return
                self._previous_segments += information
                if self.logger:
                    self.logger.debug(
                        f"DLL {self.si.address}: message segment")
                return False
            else:
                # else, this is not a segmented message. If it is the last
                # part of a segmented message add its information to previous
                # message segments and put in the recv_queue
                if self._previous_segments:
                    if self.logger:
                        self.logger.debug(
                            f"DLL {self.si.address}: final message segment")
                    self._previous_segments += information
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: "
                            f"complete message: {control.to_string()}: "
                            f"{binascii.hexlify(self._previous_segments)}")
                    self._recv_list_lock.acquire()
                    self._recv_list.append((address, control,
                                            self._previous_segments,
                                            datetime.datetime.now()))
                    self._recv_list_lock.release()
                    self._previous_segments = bytearray()
                    return True
                # else, no previous message segments, fall through

        if self.logger:
            is_response = True
            try:
                if address[0] == self.si.address:
                    is_response = False
            except IndexError:
                pass
            self.logger.debug(f"DLL {self.si.address}: received: "
                              f"{address[0]},{control.sstr(is_response)}")
            # rx_str = ""
            # if information:
            #     rx_str = f": {binascii.hexlify(information)}"
            # self.logger.debug(f"DLL {self.si.address}: received: "
            #                   f"{address[0]}.{control}{rx_str}")
        self._recv_list_lock.acquire()
        self._recv_list.append((address, control, information,
                                datetime.datetime.now()))
        self._recv_list_lock.release()

        self.count_frames_received += 1
        return True

    def _read_byte(self):
        ii = self.serial_port.read()
        if ii is None:
            # Check for Idle data link timeout, too much time between characters
            if self.si.enabled_option_25:
                to_sec = self.si.intra_frame_timeout_ms * 1000
                idle_end_time = (self._idle_data_link_start_time +
                    datetime.timedelta(seconds=to_sec))
            else:
                # unlimited time between characters
                return
            # are we reading a message and the idle time expired?
            if datetime.datetime.now() > idle_end_time:
                if self.logger:
                    self.logger.debug(f"DLL {self.si.address}: "
                                      f"=== IDLE_DATA_LINK_TIMEOUT ===")
                self.error_idle_data_link_timeout_count += 1
                for ff in range(FrameFormat.MAX):
                    if self._reading_incoming_message[ff]:
                        self._reset_read(ff)
            return

        self._idle_data_link_start_time = datetime.datetime.now()

        if self.using_frame_format == FrameFormat.UNKNOWN:
            # copy this because it can change after XID exchange
            ff_list = copy.copy(self.si.supported_frame_format_types_list)
            if not self.si.support_frame_format_only:
                ff_list += [FrameFormat.BASIC]
            for ff in ff_list:
                # if self.logger:
                #     self.logger.debug(f"DLL {self.si.address}: calling "
                #                       f"read_mode using_frame_format={ff}")
                if self._read_mode(ff, ii):
                    return
        else:
            # if self.logger:
            #     self.logger.debug(f"DLL {self.si.address}:
            #         calling read_mode using_frame_format=
            #         {self.using_frame_format}")
            if self._read_mode(self.using_frame_format, ii):
                return

        return

    def _read_mode(self, frame_format, ii):
        ff = frame_format

        # if escaping this byte
        if self._escape_next_byte[ff] and self._reading_incoming_message[ff]:
            self._escape_next_byte[ff] = False

            # check if the frame is aborted, "control escape-closing flag"
            if ii == HdlcFrame.FLAG_INT:
                if self.logger:
                    self.logger.debug(f"DLL {self.si.address}: "
                                      f"ff={ff} MESSAGE ABORTED "
                                      f"due to control escape-closing flag")
                self.error_message_aborted_count[ff] += 1
                if len(self._incoming_bytes[ff]) == 0:
                    # if self.logger:
                    #     self.logger.debug(f"DLL {self.si.address}: ff={ff} "
                    #         f"no message to abort")
                    # This is here only because sending frames requires
                    # almost no time when using the virtual serial device,
                    # therefore it is nearly impossible to abort a message in
                    # the process of being sent.
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} "
                            f"testing deleting the last message received")
                    self._recv_list_lock.acquire()
                    if len(self._recv_list) > 0:
                        addr, cntl, inf, _ = self._recv_list[-1]
                        is_r = True
                        if self.si.address in addr:
                            is_r = False
                        _tmp = (f"DLL {self.si.address}: ff={ff} deleting "
                                f"last message: {addr[0]},{cntl.sstr(is_r)}: "
                                f"{binascii.hexlify(inf)}")
                        if self.logger:
                            self.logger.info(_tmp)
                        else:
                            import sys
                            print(_tmp, file=sys.stderr)
                        del self._recv_list[-1]
                    self._recv_list_lock.release()
                self._reset_read(ff)
                return False

            # if self.logger:
            #     self.logger.debug(f"DLL {self.si.address}: received 0x{ii:x}")

            # invert the sixth bit of the escaped byte
            ii = ii ^ HdlcFrame.SIXTH_BIT_INT
            # if self.logger:
            #     self.logger.debug(f"DLL {self.si.address}: unescaped to "
            #                       f"0x{ii:x}")

            self._incoming_bytes[ff].append(ii)
            # if self.logger:
            #     self.logger.debug(f"DLL {self.si.address}: escaped "
            #         f"incoming_bytes {self._incoming_bytes[ff]}")
            return False

        if (self._reading_incoming_message[ff] and
                ii == HdlcFrame.CONTROL_OCTET_INT and
                not self.si.enabled_option_24):
            # not using Option 24 - no bit or octet insertion
            self._escape_next_byte[ff] = True
            # if self.logger:
            #     self.logger.debug(f"DLL {self.si.address}: received "
            #                       f"CONTROL_OCTET_INT "
            #                       f"0x{HdlcFrame.CONTROL_OCTET_INT:x} = "
            #                       f"0x{ii:x}, escaping next byte")
            return False

        # hunt for the start and end flag sequence
        if ii == HdlcFrame.FLAG_INT:
            res = False
            if self.si.enabled_option_24:
                # Option 24 does not escape characters, therefore FLAG_INIT
                # may be contained in the message data. Wait for the correct
                # number of bytes to be received. This option can only be
                # used with Option 22
                expected_len = self._message_length[ff]
                if expected_len == 0:
                    # start of a new message, drop the FLAG_INIT
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} "
                            f"=== START OF MESSAGE === using Option 24")
                    self._reset_read(ff)
                    self._reading_incoming_message[ff] = True
                elif len(self._incoming_bytes[ff]) < expected_len:
                    # middle of message, add to the end
                    self._incoming_bytes[ff].append(ii)
                    # if self.logger:
                    #     self.logger.debug(f"DLL {self.si.address}: "
                    #                       f"Option 24 incoming_bytes"
                    #                       f" {self._incoming_bytes[ff]}")
            else:
                if (len(self._incoming_bytes[ff]) >=
                        HdlcFrame.MINIMUM_MSG_LENGTH):
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} "
                            f"=== MESSSAGE RECEIVED === due to FLAG_INIT")
                        frame_str = binascii.hexlify(self._incoming_bytes[ff])
                        if len(frame_str) > 8:
                            frame_str = frame_str[:8]
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} read "
                            f"{len(self._incoming_bytes[ff])} bytes: "
                            f"{frame_str}...")
                    if self._process_incoming_message(ff,
                                                      self._incoming_bytes[ff]):
                        res = True
                self._reset_read(ff)
                self._reading_incoming_message[ff] = True
                if self.logger:
                    self.logger.debug(f"DLL {self.si.address}: ff={ff} "
                        f"=== START OF MESSAGE === due to FLAG_INIT")
            return res

        if not self._reading_incoming_message[ff]:
            # if we aren't reading a message, drop the bytes like noise
            return False

        self._incoming_bytes[ff].append(ii)
        # if self.logger:
        #     self.logger.debug(f"DLL {self.si.address}: "
        #                       f"incoming_bytes {self._incoming_bytes[ff]}")

        if (self.si.enabled_option_22 and self._message_length[ff] == 0 and
                frame_format >= 0):
            # unknown message length, read the length
            unkff = FrameFormat(using_segmentation=self.si.enabled_option_23)
            unkres = unkff.from_bytes(self._incoming_bytes[ff])
            if unkres == 0:
                return False
            if unkff.format != frame_format:
                # if self.logger:
                #     self.logger.error(f"DLL {self.si.address}: "
                #                       f"Frame format mismatch")
                return False
            self._message_length[ff] = unkff.message_length

            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: ff={ff} MESSAGE LENGTH set "
                                 f"to {self._message_length[ff]}")
            if 0 <= self._message_length[ff] <= 4:
                # 4.9.2 A frame length subfield value of zero indicates a
                # frame abort. A value of 1, 2, 3 or 4 shall be interpreted
                # as an invalid frame
                if self._message_length[ff] == 0:
                    self.error_message_aborted_count[ff] += 1
                else:
                    self.error_invalid_frame_length_count[ff] += 1
                self._reset_read(ff)
                self._reading_incoming_message[ff] = True
                if self.logger:
                    self.logger.debug(f"DLL {self.si.address}: ff={ff} MESSAGE ABORTED "
                                      f"due to illegal length")

        if (frame_format >= 0 and
                self.si.enabled_option_22 and self.si.enabled_option_26 and
                not self.message_verified[ff] and
                ((self.si.enabled_option_16 and
                  len(self._incoming_bytes[ff]) > 7)
                 or not self.si.enabled_option_16)):
            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: ff={ff} verifying HCS")

            new_frame = self._incoming_bytes[ff]
            if self.si.enabled_option_16:
                new_frame = self._unpack_seven_bit_frame(self._incoming_bytes[ff])
                if not new_frame:
                    # reset state variables for incoming messages
                    self._reset_read(ff)
                    return False

            self._verify_hcs(frame_format, new_frame)
            if self.message_verified[ff]:
                if self.verification_passed[ff] is False:
                    # if the verification fails, abort reading the remaining of
                    # the message
                    self.error_hcs_verification_failure_count[ff] += 1
                    self._reset_read(ff)
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} MESSAGE ABORTED "
                                          f"due to failed HCS")
                else:
                    if self.logger:
                        self.logger.debug(f"DLL {self.si.address}: ff={ff} HCS verified")

        # check for end of message when using frame format without octet
        # insertion to signify end of frame
        if (self.si.enabled_option_22 and self.si.enabled_option_24 and
                len(self._incoming_bytes[ff]) == self._message_length[ff] and
                len(self._incoming_bytes[ff]) > 0):
            # end of message
            if self.logger:
                self.logger.debug(f"DLL {self.si.address}: ff={ff} === MESSSAGE "
                                 f"RECEIVED === due to Option 24, length")
            if self._process_incoming_message(ff, self._incoming_bytes[ff]):
                return True
        return False

    def _reset_read(self, frame_format):
        self._incoming_bytes[frame_format] = bytearray()
        self._escape_next_byte[frame_format] = False
        self._reading_incoming_message[frame_format] = False
        if self.si.enabled_option_22:
            self._message_length[frame_format] = 0
        if self.si.enabled_option_26:
            self.message_verified[frame_format] = False
            self.verification_passed[frame_format] = None
        return

    def _unpack_seven_bit_frame(self, in_frame):
        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: SBDPT unpacking message: {in_frame}")

        new_frame = bytearray()

        eight_octet_count = len(in_frame) // 8
        for octet_count in range(eight_octet_count):
            final_octet = in_frame[octet_count * 8 + 7] << 1
            for ii in in_frame[octet_count * 8:octet_count * 8 + 7]:
                if ii & 0x80:
                    self.logger.error(f"DLL {self.si.address}: SBDPT error "
                                      f"with byte {ii} in frame {in_frame}")
                    return bytearray()
                iii = ii | (final_octet & 0x80)
                new_frame += iii.to_bytes(1, byteorder="big")
                final_octet = final_octet << 1

        final_octet_count = len(in_frame) % 8
        final_octet = in_frame[-1] << (8 - final_octet_count + 1)
        for octet_count in range(final_octet_count, 1, -1):
            ii = in_frame[-octet_count]
            if ii & 0x80:
                self.logger.error(f"DLL {self.si.address}: SBDPT error with "
                                  f"byte {ii} in frame {in_frame}")
                return bytearray()
            iii = ii | (final_octet & 0x80)
            new_frame += iii.to_bytes(1, byteorder="big")
            final_octet = final_octet << 1

        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: SBDPT unpacked message: "
                              f"{binascii.hexlify(new_frame)}")

        return new_frame

    def _update_hdlc_parameters(self, hdlcp, set_to_starting):
        if self.logger:
            self.logger.debug(f"DLL {self.si.address}: updating system settings")
        self.si.address_field_count = hdlcp.address_field_count
        self.si.intra_frame_timeout_ms = hdlcp.intra_frame_timeout_ms
        self.si.supported_frame_format_types_list = hdlcp.supported_frame_format_types_list
        old_ff = self.using_frame_format
        if set_to_starting:
            self.si.enabled_option_22 = False
            self.using_frame_format = FrameFormat.UNKNOWN
        elif self.si.supported_frame_format_types_list:
            self.si.enabled_option_22 = True
            self.using_frame_format = (
                self.si.supported_frame_format_types_list[0])

        if old_ff != self.using_frame_format:
            if self.logger:
                self.logger.debug(
                    f"DLL {self.si.address}: using_frame_format changed from "
                    f"{old_ff} to {self.using_frame_format}")

        for ff in range(FrameFormat.UNKNOWN, FrameFormat.MAX):
            self._reset_read(ff)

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
        return True

    def _verify_hcs(self, frame_format, new_frame):

        self.message_verified[frame_format] = False

        if frame_format == 0:
            address_start = 1
        elif 0 < frame_format < 8:
            address_start = 2
        elif frame_format == 8:
            address_start = 3
        else:
            raise Exception(f"DLL {self.si.address}: Unsupported frame "
                            f"format {frame_format}")

        if len(new_frame) < address_start + 1:
            # exit if the frame is too short
            return

        # Multiple address fields
        if self.si.enabled_option_21:
            # provides the ability to have more than one address field in a
            # consecutive manner following the opening flag
            address_end = address_start
            for _ in range(self.si.address_field_count):
                if len(new_frame) < address_start:
                    # exit if the frame is too short
                    return
                addr_len, addr = AddressField.unpack(new_frame[address_start:],
                                                     self.si.enabled_option_7)
                address_end += addr_len
                address_start += addr_len
        else:
            address_end, _ = AddressField.unpack(new_frame[address_start:],
                                                 self.si.enabled_option_7)
            address_end += address_start

        if len(new_frame) < address_end + 1:
            # the frame is still too short
            return

        control_len = 1
        cf_format = ControlField.control_field_format(new_frame[address_end])
        if cf_format in [ControlField.I_FORMAT, ControlField.S_FORMAT]:
            if self.si.enabled_option_10_1:
                control_len = 2
            elif self.si.enabled_option_10_2:
                control_len = 4
            elif self.si.enabled_option_10_3:
                control_len = 8

        fcs_len = 2
        if self.si.enabled_option_14_2:
            fcs_len = 1
        elif self.si.enabled_option_14_1:
            fcs_len = 4

        hcs_end = address_end + control_len + fcs_len
        if len(new_frame) < hcs_end:
            # exit if the frame is too short
            return

        # HCS can only be used with Option 22. It is the same size and
        # polynomial as the FCS. Frames that do not have an information
        # field do not contain an HCS
        hdr = new_frame[:hcs_end-fcs_len]
        if fcs_len == 1:
            if self.crc8_func is None:
                self.crc8_func = crccheck.crc.Crc(8, 0x07, 0xff,
                                                  True, True, 0xff)
            hcs = self.crc8_func.calc(hdr)
            match = hcs.to_bytes(1, "big") == new_frame[len(hdr):len(
                hdr)+fcs_len]
        elif fcs_len == 4:
            hcs = crccheck.crc.Crc32IsoHdlc().calc(hdr)
            match = hcs.to_bytes(4, "big") == new_frame[len(hdr):len(
                hdr)+fcs_len]
        else:  # fcs_len == 2
            hcs = crccheck.crc.Crc16IsoHdlc().calc(hdr)
            match = hcs.to_bytes(2, "big") == new_frame[len(hdr):len(
                hdr)+fcs_len]
        if match:
            self.verification_passed[frame_format] = True
        else:
            self.verification_passed[frame_format] = False
        self.message_verified[frame_format] = True
        return

    pass
