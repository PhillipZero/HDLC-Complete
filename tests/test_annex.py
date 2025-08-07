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
import csv
import datetime
import logging
import os
import sys
import threading
import time
import unittest

sys.path.append('..')
sys.path.append('../iso13239')

from support import hdlc_interface, serial_port_configuration
from iso13239 import logging_setup
from iso13239 import operational_mode
from iso13239.address_field import AddressField
from iso13239.frame_format import FrameFormat
from iso13239.network_layer import NetworkLayer
from support.virtual_serial_port_ipc import VirtualSerialPortIpc


serial_port_configuration_filename = os.path.join("configs",
                                            "serial_port_configuration_ipc.yml")


# the method reads from the object and echos the data using stream or send
def read_thread(stop_thread, obj, addr, echo=False):
    while not stop_thread.is_set():
        read_bytes = obj.read()
        if read_bytes is None:
            time.sleep(0.1)
        else:
            if echo == "drop":
                pass
            elif echo == "stream":
                obj.stream(addr, read_bytes)
            elif echo == "send":
                obj.send(addr, read_bytes)
    return


def disconnect_thread(cl, addr, lgr):
    """
    calls setup_data_link on the object, then exits.
    """
    cl.disconnect_data_link(addr)
    lgr.debug(f"Class {cl.si.address}: disconnect_thread is done")


def setup_thread(cl, addr, lgr):
    """
    calls setup_data_link on the object, then exits.
    """
    cl.setup_data_link(addr, blocking=True)
    lgr.debug(f"Class {cl.si.address}: setup_thread is done")


def testing_initialize_variables(cl1, cl2):
    # put the nodes into testing mode
    cl1.testing_initialize_variables()
    cl2.testing_initialize_variables()

    # wait an indefinite time for the main threads to get blocked waiting
    # for messages.
    while (not cl1.network_layer.test_blocked.is_set() or
           not cl2.network_layer.test_blocked.is_set()):
        time.sleep(0.01)

    return


def xid_thread(cl, addr, lgr):
    """
    calls exchange_identification on the object, then exits.
    """
    cl.exchange_identification(addr, blocking=True)
    lgr.debug(f"Class {cl.si.address}: exchange_identification is done")


class TestAnnex(unittest.TestCase):

    ADDRESS = 1
    DO_STOP = threading.Event()

    BAUD_RATE = 115200

    NO_FRAME_FORMAT = hdlc_interface.HdlcInterface.NO_FRAME_FORMAT

    serial_port_config = None
    ipc_port = 19921

    def setUp(self):
        self.cl1 = None
        self.cl2 = None

    def tearDown(self):
        if self.cl1:
            self.cl1.close()
            self.cl1 = None
        if self.cl2:
            self.cl2.close()
            self.cl2 = None

    @staticmethod
    def _compare_message_logs(expected, test_output, column="messages",
                              rows=(0, -1), strict=True):
        if column == "messages":
            index = 2
        elif column == "bytes":
            index = 3
        else:
            print(f'column value must be "messages" or "bytes"')
            return False

        if not os.path.isfile(expected):
            print(f"expected file missing: {expected}")
            return False
        if not os.path.isfile(test_output):
            print(f"test_output file missing: {test_output}")
            return False

        direction_idx = 1

        expected_msg_list = []
        expected_direction_list = []
        with open(expected) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                expected_direction_list.append(row[direction_idx])
                expected_msg_list.append(row[index])
        # put an extra item at the end, so it gets removed by the
        # default "rows" argument and not actual data
        expected_direction_list.append(0)
        expected_msg_list.append(b"")

        test_msg_list = []
        test_direction_list = []
        with open(test_output) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_direction_list.append(row[direction_idx])
                test_msg_list.append(row[index])
        # put an extra item at the end, so it gets removed by the
        # default "rows" argument and not actual data
        test_direction_list.append(0)
        test_msg_list.append(b"")

        # only compare the expected messages
        ex_len = len(expected_msg_list)
        test_msg_list = test_msg_list[:ex_len]
        test_direction_list = test_direction_list[:ex_len]

        expected_direction_list = expected_direction_list[rows[0]:rows[1]]
        expected_msg_list = expected_msg_list[rows[0]:rows[1]]
        test_direction_list = test_direction_list[rows[0]:rows[1]]
        test_msg_list = test_msg_list[rows[0]:rows[1]]

        if not strict:
            # if not strict, the messages can be in any order
            expected_direction_list = sorted(expected_direction_list)
            expected_msg_list = sorted(expected_msg_list)
            test_direction_list = sorted(test_direction_list)
            test_msg_list = sorted(test_msg_list)

        if (expected_msg_list == test_msg_list and
                expected_direction_list == test_direction_list):
            return True

        if expected_msg_list != test_msg_list:
            print(f"expected: {expected_msg_list}", file=sys.stderr)
            print(f"received: {test_msg_list}", file=sys.stderr)

        if expected_direction_list != test_direction_list:
            print(f"expected directions: {expected_direction_list}", file=sys.stderr)
            print(f"received directions: {test_direction_list}", file=sys.stderr)
        return False

    def _open_ports(self, system_information_filename1,
                    system_information_filename2, logger,
                    record_filename=""):
        global serial_port_configuration_filename

        spc_fname = os.path.join(os.path.dirname(__file__),
                                 serial_port_configuration_filename)
        if not TestAnnex.serial_port_config:
            self.serial_port_config = serial_port_configuration.SerialPortConfiguration(logger)
            res = self.serial_port_config.read(spc_fname)
            self.assertTrue(res)
        serial_type = self.serial_port_config.serial_port_type

        # start the test with a clean record file
        if os.path.isfile(record_filename):
            logger.info(f"removed {record_filename}")
            os.remove(record_filename)

        serial_filename = record_filename.replace(".log", ".serial")
        if serial_type == VirtualSerialPortIpc.TYPE:
            if not serial_filename:
                import tempfile
                tmp = tempfile.NamedTemporaryFile(delete=False)
                serial_filename = tmp.name
            else:
                # start the test with a clean serial file
                if os.path.isfile(serial_filename):
                    logger.info(f"removed {serial_filename}")
                    os.remove(serial_filename)
        else:
            serial_filename = ""

        # reset message_id to zero so the test logs generate consistent
        # message_id values
        NetworkLayer.message_id = 0

        # try opening twice before failing
        for _ in range(2):
            hi = hdlc_interface.HdlcInterface(system_information_filename1,
                                              spc_fname, record_filename,
                                              serial_filename, logger)
            self.cl1 = hi.create_new_hdlc_client(0, TestAnnex.ipc_port)

            hi = hdlc_interface.HdlcInterface(system_information_filename2,
                                              spc_fname, record_filename,
                                              serial_filename, logger)
            self.cl2 = hi.create_new_hdlc_client(1, TestAnnex.ipc_port)

            TestAnnex.ipc_port += 2

            if self.cl1 and self.cl2:
                # break out if both are created successfully
                break
            if self.cl1:
                self.cl1.close()
            if self.cl2:
                self.cl2.close()
            continue

        if not self.cl1:
            self.assertTrue(False)
        self.cl1.open()

        if not self.cl2:
            self.cl1.close()
            self.assertTrue(False)
        self.cl2.open()

        if (self.cl1.serial_interface.virtual !=
                self.cl2.serial_interface.virtual):
            # ensure both are using virutal or real serial ports
            self.cl1.close()
            self.cl2.close()
            self.cl1 = None
            self.cl2 = None
            self.assertTrue(False)

        return self.cl1, self.cl2

    @staticmethod
    def _setup_links(logger, cl1, addr, cl2, queue_size=8):
        th = threading.Thread(target=setup_thread, args=(cl1, addr, logger))
        th.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        # increase the incoming queue size so we don't need to read
        cl1.network_layer.si.window_size_rx = queue_size
        cl2.network_layer.si.window_size_rx = queue_size
        # cl1.network_layer._incoming_queue = queue.Queue(maxsize=queue_size)
        # cl2.network_layer._incoming_queue = queue.Queue(maxsize=queue_size)

        # put the nodes into testing mode
        testing_initialize_variables(cl1, cl2)

        th.join()
        return

    @staticmethod
    def _wait_for_all_messages(logger, cl1, cl2):
        if logger:
            logger.debug(f"*** waiting for all messages ...")

        cl1_i = cl1.network_layer.count_i_frames_received
        cl1_s = cl1.network_layer.count_s_frames_received
        cl1_u = cl1.network_layer.count_u_frames_received
        cl2_i = cl2.network_layer.count_i_frames_received
        cl2_s = cl2.network_layer.count_s_frames_received
        cl2_u = cl2.network_layer.count_u_frames_received
        time.sleep(1.0)

        while not (cl1_i == cl1.network_layer.count_i_frames_received and
                   cl1_s == cl1.network_layer.count_s_frames_received and
                   cl1_u == cl1.network_layer.count_u_frames_received and
                   cl2_i == cl2.network_layer.count_i_frames_received and
                   cl2_s == cl2.network_layer.count_s_frames_received and
                   cl2_u == cl2.network_layer.count_u_frames_received):
            if logger:
                logger.info(f"*** waiting for last messages ...")
            cl1_i = cl1.network_layer.count_i_frames_received
            cl1_s = cl1.network_layer.count_s_frames_received
            cl1_u = cl1.network_layer.count_u_frames_received
            cl2_i = cl2.network_layer.count_i_frames_received
            cl2_s = cl2.network_layer.count_s_frames_received
            cl2_u = cl2.network_layer.count_u_frames_received
            time.sleep(1.0)

        if logger:
            logger.debug(f"*** final message counts: ")
            logger.debug(f"Client {cl1.si.address}: (i/s/u)=({cl1_i},{cl1_s},{cl1_u})")
            logger.debug(f"Client {cl2.si.address}: (i/s/u)=({cl2_i},{cl2_s},{cl2_u})")

        return

    def test_ex_b_2_1_1_nrm_start_up_secondary_i_frames(self):
        """
        B.2.1.1 NRM start-up procedure and secondary only information transfer
        :return:
        """
        ln = "ex_b_2_1_1_nrm_start_up_secondary_i_frames.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        self.assertEqual(operational_mode.NRM,
                         pri.network_layer.operational_mode)
        self.assertEqual(operational_mode.NRM,
                         sec.network_layer.operational_mode)

        msg3 = b"RR0,P"
        msg4 = b"I0,0"
        msg5 = b"I1,0"
        msg6 = b"I2,0F"
        msg7 = b"RR3,P"
        msg8 = b"I3,0"
        msg9 = b"I4,0"
        msg10 = b"I5,0F"

        logger.debug("V"*80)
        testing_initialize_variables(pri, sec)

        pri.ready()

        logger.debug("writing ...")
        sec.write(sec.si.address, msg4)
        sec.write(sec.si.address, msg5)
        sec.write(sec.si.address, msg6, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        logger.debug("waiting for P-bit ...")
        sec.write(sec.si.address, msg8)
        sec.write(sec.si.address, msg9)
        sec.write(sec.si.address, msg10, final=True)

        logger.debug("w"*80)
        pri.testing_allow_next_outgoing(msg=msg7)
        sec.testing_allow_next_incoming(msg7)

        sec.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_outgoing(msg=msg9)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while pri.network_layer.count_i_frames_received < 6:
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_1_2_nrm_start_up_primary_i_frames(self):
        """
        B.2.1.2 NRM start-up procedure and primary only information transfer
        :return:
        """
        ln = "ex_b_2_1_2_nrm_start_up_primary_i_frames.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        self.assertEqual(operational_mode.NRM,
                         pri.network_layer.operational_mode)
        self.assertEqual(operational_mode.NRM,
                         sec.network_layer.operational_mode)

        msg3 = b"I0,0"
        msg4 = b"I1,0P"
        msg5 = b"RR2,F"
        msg6 = b"I2,0"
        msg7 = b"I3,0"
        msg8 = b"I4,0P"

        logger.debug("V"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg5)

        logger.debug("w"*80)
        logger.debug("waiting for P-bit ...")
        pri.write(sec.si.address, msg6)
        pri.write(sec.si.address, msg7)
        pri.write(sec.si.address, msg8, final=True)

        pri.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_outgoing(msg=msg7)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while sec.network_layer.count_i_frames_received < 5:
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_1_3_nrm_information_transfer_pri_and_sec(self):
        """
        B.2.1.3 NRM information transfer by primary and secondary
        :return:
        """
        ln = "ex_b_2_1_3_nrm_information_transfer_pri_and_sec.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_1_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"I0,3"
        msg7 = b"I1,3F"
        msg8 = b"I3,2"
        msg9 = b"I4,2P"
        msg10 = b"I2,5F"
        msg11 = b"I5,3"

        logger.debug("V"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        logger.debug("S"*80)
        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        logger.debug("P"*80)
        pri.write(sec.si.address, msg8)
        pri.write(sec.si.address, msg9, final=True)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        logger.debug("s"*80)
        sec.write(sec.si.address, msg10, final=True)

        pri.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        logger.debug("p"*80)
        pri.write(sec.si.address, msg11)

        sec.testing_allow_next_outgoing(msg=msg10)
        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        pri.testing_allow_next_outgoing(msg=msg11)
        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_2_1_nrm_startup_command_error(self):
        """
        B.2.2.1 NRM start-up command error
        :return:
        """
        ln = "ex_b_2_2_1_nrm_startup_command_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in SNRM,P
        pri.network_layer.dll.serial_port.port.replace_bytes([3], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"

        logger.debug("V"*80)
        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)

        while sec.network_layer.count_i_frames_received < 1:
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_2_2_nrm_primary_information_frame_error(self):
        """
        B.2.2.2 NRM primary information frame error
        :return:
        """
        ln = "ex_b_2_2_2_nrm_primary_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in I1,0
        pri.network_layer.dll.serial_port.port.replace_bytes([20], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"I0,1"
        msg7 = b"I1,1F"
        msg8 = msg4
        msg9 = msg5
        msg10 = b"I3,2P"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        logger.debug("S"*80)
        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg5)

        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.write(sec.si.address, msg10, final=True)

        pri.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_2_3_nrm_primary_poll_frame_error(self):
        """
        B.2.2.3 NRM primary poll frame error
        :return:
        """
        ln = "ex_b_2_2_3_nrm_primary_poll_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_2_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in I2,0P
        pri.network_layer.dll.serial_port.port.replace_bytes([29], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"RR0,P"
        msg7 = b"I0,2"
        msg8 = b"I1,2F"
        msg9 = msg5
        msg10 = b"I3,2"
        msg11 = b"I4,2"
        msg12 = b"I5,2P"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        logger.debug("S"*80)
        sec.write(sec.si.address, msg7)
        sec.write(sec.si.address, msg8, final=True)

        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg6)

        sec.testing_allow_next_outgoing(msg=msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.write(sec.si.address, msg10)
        pri.write(sec.si.address, msg11)
        pri.write(sec.si.address, msg12, final=True)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        pri.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_outgoing(msg=msg10)
        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_3_1_nrm_startup_response_error(self):
        """
        B.2.3.1 NRM start-up response error
        :return:
        """
        ln = "ex_b_2_3_1_nrm_startup_response_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_3_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in UA,F
        sec.network_layer.dll.serial_port.port.replace_bytes([1], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"

        logger.debug("P"*80)
        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)

        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        while (sec.network_layer.count_i_frames_received < 1 or
               pri.network_layer.count_i_frames_received < 0):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_3_2_a_nrm_secondary_information_frame_error(self):
        """
        B.2.3.2.a NRM secondary information frame error
        :return:
        """
        ln = "ex_b_2_3_2_a_nrm_secondary_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_3_2_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in 10,3
        sec.network_layer.dll.serial_port.port.replace_bytes([9], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0P"
        msg6 = b"msg6=I0,3"
        msg7 = b"msg7=I1,3F"
        msg8 = b"msg8=I3,0"
        msg9 = b"msg9=I4,0P"
        msg10 = msg6
        msg11 = msg7
        msg12 = b"msg12=I5,2"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg7)

        pri.write(sec.si.address, msg8)
        pri.write(sec.si.address, msg9, final=True)

        pri.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # retransmitted frames
        sec.testing_allow_next_outgoing(msg=msg10)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        pri.write(sec.si.address, msg12)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_3_2_b_nrm_secondary_information_frame_error(self):
        """
        B.2.3.2.b NRM secondary information frame error
        :return:
        """
        ln = "ex_b_2_3_2_b_nrm_secondary_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_3_2_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in 10,3
        sec.network_layer.dll.serial_port.port.replace_bytes([9], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"I0,3"
        msg7 = b"I1,3F"
        msg8 = b"RR0,P"
        msg9 = msg6
        msg10 = msg7
        msg11 = b"I3,2"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        # msg6 is dropped
        pri.testing_allow_next_incoming(msg7)

        pri.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_incoming(msg8)

        # frames 9 and 10 are retransmitted
        sec.testing_allow_next_outgoing(msg=msg9)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        pri.write(sec.si.address, msg11)

        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_3_3_a_nrm_secondary_final_frame_error(self):
        """
        B.2.3.3.a NRM secondary final frame error
        :return:
        """
        ln = "ex_b_2_3_3_a_nrm_secondary_final_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_3_3_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in I1,3F
        sec.network_layer.dll.serial_port.port.replace_bytes([20], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"I0,3"
        msg7 = b"I1,3F"
        msg8 = b"I3,1"
        msg9 = b"I4,1P"
        msg10 = msg7
        msg11 = b"I2,5F"
        msg12 = b"I5,3"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        # msg7 is dropped

        pri.write(sec.si.address, msg8)
        pri.write(sec.si.address, msg9, final=True)

        pri.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # msg10 is retransmitted
        sec.write(sec.si.address, msg11, final=True)

        sec.testing_allow_next_outgoing(msg=msg10)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        pri.write(sec.si.address, msg12)

        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_2_3_3_b_nrm_secondary_final_frame_error(self):
        """
        B.2.3.3.b NRM secondary final frame error
        :return:
        """
        ln = "ex_b_2_3_3_b_nrm_secondary_final_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_2_3_3_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # cause an error in I1,3F
        sec.network_layer.dll.serial_port.port.replace_bytes([20], [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg5 = b"I2,0P"
        msg6 = b"I0,3"
        msg7 = b"I1,3F"
        msg8 = b"RR1,P"
        msg9 = msg7
        msg10 = b"I2,3F"
        msg11 = b"I3,3"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        pri.write(sec.si.address, msg5, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7, final=True)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        # msg7 is dropped

        pri.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_incoming(msg8)

        sec.write(sec.si.address, msg10, final=True)

        sec.testing_allow_next_outgoing(msg=msg9)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        pri.write(sec.si.address, msg11)

        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_1_1_arm_statup_and_secondary_information_transfer(self):
        """
        B.3.1.1 ARM start-up procedure and secondary only information transfer
        :return:
        """
        ln = "ex_b_3_1_1_arm_statup_and_secondary_information_transfer.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"
        msg6 = b"I2,0"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        sec.write(sec.si.address, msg3)
        sec.write(sec.si.address, msg4)

        sec.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.testing_allow_next_outgoing()  # RR2
        sec.testing_allow_next_incoming()

        # indefinite time ...
        time.sleep(1.234)

        sec.write(sec.si.address, msg6)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        pri.testing_allow_next_outgoing()  # RR3
        sec.testing_allow_next_incoming()

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_s_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_1_2_arm_primary_and_secondary_contention(self):
        """
        B.3.1.2 ARM primary and secondary information transfer with
        contention situation
        :return:
        """
        ln = "ex_b_3_1_2_arm_primary_and_secondary_contention.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # simulate contention by setting the bytes of the first two messages to
        # zero
        cidx = list(range(6, 26))
        cbytes = [b'\x00'] * len(cidx)
        pri.network_layer.dll.serial_port.port.replace_bytes(cidx, cbytes)

        cidx = list(range(7, 26))
        cbytes = [b'\x00'] * len(cidx)
        sec.network_layer.dll.serial_port.port.replace_bytes(cidx, cbytes)

        # increase the reply delay for the secondary to ensure it doesn't
        # send an RR after receiving the primaries first retransmitted frame
        sec.network_layer.si.reply_delay_ms = 500

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I0,0"
        msg5 = b"I1,0P"
        msg6 = b"I1,0"
        msg7 = msg3
        msg8 = msg5
        msg9 = msg4

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        # the following four messages are corrupted due to contention
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg5, final=True)
        sec.write(sec.si.address, msg4)
        sec.write(sec.si.address, msg6)

        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        logger.debug("waiting for timeout ...")
        pri.testing_allow_next_outgoing(msg=msg7)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        self.assertEqual(1, pri.network_layer.count_i_frame_retransmit_timeouts)
        # sometimes Sec times-out, sometimes it responds to I1,0P before its
        # timer expires
        self.assertIn(sec.network_layer.count_i_frame_retransmit_timeouts,
                      [0, 1])

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(0, 2)))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(2, 6), strict=False))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(6, -1)))
        return

    def test_ex_b_3_2_1_arm_startup_command_error(self):
        """
        B.3.2.1 ARM start-up command error
        :return:
        """
        ln = "ex_b_3_2_1_arm_startup_command_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        pri.network_layer.dll.serial_port.port.replace_bytes([1], [b"\x00"])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        self.assertEqual(1, pri.network_layer.count_u_frame_retransmit_timeouts)
        self.assertEqual(0, sec.network_layer.count_u_frame_retransmit_timeouts)

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_2_2_arm_primary_information_frame_error(self):
        """
        B.3.2.2 ARM primary information frame error
        :return:
        """
        ln = "ex_b_3_2_2_arm_primary_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the error bytes
        pri.network_layer.dll.serial_port.port.replace_bytes([10],
                                                             [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0P"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        # msg3 is corrupted and not received by Sec
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg4)
        # msg4 is dropped

        sec.testing_allow_next_outgoing(msg=b"RR0,F")
        pri.testing_allow_next_incoming(b"RR0,F")

        # Primary retransmits
        logger.debug("waiting for timeout ...")
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_s_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        self.assertEqual(1, pri.network_layer.count_checkpoint_recovery)

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_2_3_arm_primary_poll_information_frame_error(self):
        """
        B.3.2.3 ARM primary poll information frame error

        Note: the figure has an incorrect value in "Retransmitted frame",
        I believe it sould be "I1,0"
        :return:
        """
        ln = "ex_b_3_2_3_arm_primary_poll_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_2_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the error bytes
        pri.network_layer.dll.serial_port.port.replace_bytes([18],
                                                             [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0P"
        msg5 = b"RR1"
        msg6 = b"I1,0"
        msg7 = b"I2,0P"
        msg8 = b"RR3,F"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3, final=False)
        pri.write(sec.si.address, msg4, final=True)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg5)

        pri.write(sec.si.address, msg7, final=True)

        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg6)

        pri.testing_allow_next_outgoing(msg=msg7)
        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        sec.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_incoming(msg8)

        logger.debug("waiting for timeout ...")
        while (sec.network_layer.count_i_frames_received < 3 or
               pri.network_layer.count_s_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_3_1_arm_startup(self):
        """
        B.3.3.1 ARM start-up

        :return:
        """
        ln = "ex_b_3_3_1_arm_startup.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_3_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the error bytes
        sec.network_layer.dll.serial_port.port.replace_bytes([2],
                                                             [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_3_2_arm_secondary_information_frame_error(self):
        """
        B.3.3.2 ARM secondary information frame error
        :return:
        """
        ln = "ex_b_3_3_2_arm_secondary_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_3_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the error bytes
        sec.network_layer.dll.serial_port.port.replace_bytes([10],
                                                             [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        sec.write(sec.si.address, msg3)
        sec.write(sec.si.address, msg4)

        sec.testing_allow_next_outgoing(msg=msg3)
        # msg3 is corrupted and not received by Sec
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_incoming(msg4)
        # msg4 is dropped

        pri.testing_allow_next_outgoing(msg=b"RR0,P")
        sec.testing_allow_next_incoming(b"RR0,P")

        sec.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (pri.network_layer.count_i_frames_received < 2 or
               sec.network_layer.count_s_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_3_3_3_arm_secondary_final_information_frame_error(self):
        """
        B.3.3.3 ARM secondary final information frame error
        :return:
        """
        ln = "ex_b_3_3_3_arm_secondary_final_information_frame_error.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_3_3_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the error bytes
        sec.network_layer.dll.serial_port.port.replace_bytes([10],
                                                             [b'\x00'])

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0"
        msg4 = b"I1,0"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        sec.write(sec.si.address, msg3)
        sec.testing_allow_next_outgoing(msg=msg3)

        sec.testing_allow_next_outgoing(msg=msg3)
        sec.write(sec.si.address, msg4)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (pri.network_layer.count_i_frames_received < 2 or
               sec.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_1_1_a_nrm_startup_and_secondary_information(self):
        """
        B.4.1.1 NRM start-up procedure and secondary only information transfer
        :return:
        """
        ln = "ex_b_4_1_1_a_nrm_startup_and_secondary_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_1_1_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"RR0,P"
        msg4 = b"I0,0"
        msg5 = b"I1,0"
        msg6 = b"RR1"
        msg7 = b"I2,0"
        msg8 = b"RR2"
        msg9 = b"I3,0"
        msg10 = b"RR3"
        msg11 = b"I4,0F"
        msg12 = b"RR4"
        msg13 = b"RR5,P"
        msg14 = b"RR0,F"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        pri.ready()
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)

        logger.debug("writing ...")
        sec.write(sec.si.address, msg4)
        sec.write(sec.si.address, msg5)
        sec.write(sec.si.address, msg7)
        sec.write(sec.si.address, msg9)
        sec.write(sec.si.address, msg11, final=True)

        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg6)

        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_incoming(msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_outgoing(msg=msg10)
        sec.testing_allow_next_incoming(msg10)

        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        pri.testing_allow_next_outgoing(msg=msg12)
        sec.testing_allow_next_incoming(msg12)

        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        pri.testing_allow_next_outgoing(msg=msg13)
        sec.testing_allow_next_incoming(msg13)

        sec.testing_allow_next_outgoing(msg=msg14)
        pri.testing_allow_next_incoming(msg14)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (pri.network_layer.count_i_frames_received < 5 or
               pri.network_layer.count_s_frames_received < 1 or
               sec.network_layer.count_s_frames_received < 6):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(0, 2)))
        # sometimes the RR are not interleaved due to thread timing
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(2, 12), strict=False))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(12, -1)))
        return

    def test_ex_b_4_1_1_b_nrm_startup_and_secondary_information(self):
        """
        B.4.1.1 NRM start-up procedure and secondary only information transfer
        :return:
        """
        ln = "ex_b_4_1_1_b_nrm_startup_and_secondary_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_1_1_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        pri.network_layer.si.ack_every_n_frames = 3
        pri.network_layer.si.reply_delay_ms = 2000

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg4 = b"I0,0"
        msg5 = b"I1,0"
        msg6 = b"I2,0"
        msg7 = b"I3,0"
        msg9 = b"I4,0F"

        logger.debug("P"*80)
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        sec.write(sec.si.address, msg4)
        sec.write(sec.si.address, msg5)
        sec.write(sec.si.address, msg6)
        sec.write(sec.si.address, msg7)
        sec.write(sec.si.address, msg9, final=True)

        pri.testing_allow_next_outgoing()
        sec.testing_allow_next_incoming()

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        sec.testing_allow_next_outgoing(msg=msg7)
        pri.testing_allow_next_outgoing(msg=b"RR3")
        sec.testing_allow_next_incoming(b"RR3")

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        sec.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (pri.network_layer.count_i_frames_received < 5 or
               pri.network_layer.count_s_frames_received < 1 or
               sec.network_layer.count_s_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(0, 2)))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(2, 9), strict=False))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(9, -1)))
        return

    def test_ex_b_4_1_2_a_nrm_startup_and_primary_information(self):
        """
        B.4.1.2.a NRM start-up procedure and primary only information transfer
        :return:
        """
        ln = "ex_b_4_1_2_a_nrm_startup_and_primary_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_1_2_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0P"
        msg4 = b"I1,0"
        msg5 = b"RR1,F"
        msg6 = b"I2,0P"
        msg7 = b"I3,0"
        msg8 = b"RR3,F"
        msg9 = b"I4,0P"
        msg10 = b"I5,0"
        msg11 = b"RR5,F"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)

        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg5)
        pri.write(sec.si.address, msg6)
        pri.write(sec.si.address, msg7)
        
        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.testing_allow_next_outgoing(msg=msg7)
        
        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)
        
        pri.write(sec.si.address, msg9)
        pri.write(sec.si.address, msg10)

        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        sec.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_s_frames_received < 3 or
               sec.network_layer.count_s_frames_received < 0):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(0, 3)))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(3, 10), strict=False))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(10, -1)))
        return

    def test_ex_b_4_1_2_b_nrm_startup_and_primary_information(self):
        """
        B.4.1.2.b NRM start-up procedure and primary only information transfer
        :return:
        """
        ln = "ex_b_4_1_2_b_nrm_startup_and_primary_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_1_2_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_ack_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"I0,0P"
        msg4 = b"I1,0"
        msg5 = b"RR1,F"
        msg6 = b"I2,0"
        msg7 = b"I3,0"
        msg8 = b"I4,0"
        msg9 = b"I5,0P"
        msg10 = b"RR6,F"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(sec.si.address, msg3)
        pri.write(sec.si.address, msg4)
        
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg5)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.write(sec.si.address, msg6, final=False)
        pri.write(sec.si.address, msg7, final=False)
        pri.write(sec.si.address, msg8, final=False)
        pri.write(sec.si.address, msg9, final=True)

        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        pri.testing_allow_next_outgoing(msg=msg7)
        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        pri.testing_allow_next_outgoing(msg=msg9)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        sec.testing_allow_next_outgoing(msg=msg10)
        pri.testing_allow_next_incoming(msg10)

        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_s_frames_received < 2 or
               sec.network_layer.count_s_frames_received < 0):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.debug("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_1_3_nrm_startup_and_pri_sec_information(self):
        """
        B.4.1.3 NRM start-up procedure and primary/secondary information
        transfer
        :return:
        """
        ln = "ex_b_4_1_3_nrm_startup_and_pri_sec_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_1_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,1"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,1"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,2"
        msg10 = b"msg10=I4,2"
        msg11 = b"msg11=I3,4"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=I5,4"
        msg14 = b"msg14=I5,5"
        msg15 = b"msg15=I6,5"
        msg16 = b"msg16=I7,5"
        msg17 = b"msg17=I6,7"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg11)

        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg9)

        # because the outgoing queue has been pre-loaded, the actual outgoing
        # message is one prior to the input value
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_outgoing(msg=msg8)

        sec.write(addr, msg10)
        sec.write(addr, msg14)
        sec.write(addr, msg17)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        sec.testing_allow_next_outgoing(msg=msg10)

        pri.write(addr, msg12)
        pri.write(addr, msg13)
        pri.write(addr, msg15)
        pri.write(addr, msg16)

        pri.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        pri.testing_allow_next_outgoing(msg=msg13)
        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 8 or
               pri.network_layer.count_i_frames_received < 7):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_2_1_nrm_rej_capability(self):
        """
        B.4.2.1 NRM REJ capability
        :return:
        """
        ln = "ex_b_4_2_1_nrm_rej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,2"
        msg10 = b"msg10=REJ2"
        msg11 = b"msg11=I4,2"
        msg12 = b"msg12=I3,2"
        msg13 = b"msg13=I2,3"
        msg14 = b"msg14=I4,2"
        msg15 = b"msg15=I3,4"
        msg16 = b"msg16=I5,3"
        msg17 = b"msg17=I4,5"
        msg18 = b"msg18=I6,4"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg11)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg12)
        sec.write(addr, msg14)
        sec.write(addr, msg16)
        sec.write(addr, msg18)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([46],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        pri.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # msg6 is not incoming because it was corrupted and dropped
        sec.testing_allow_next_incoming(msg8)
        # secondary sends REJ2
        sec.testing_allow_next_outgoing(msg=msg10)

        # primary reads REJ2
        pri.testing_allow_next_incoming(msg10)

        sec.testing_allow_next_outgoing(msg=msg12)

        # primary begins retransmissions
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg12)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        if sec.network_layer.count_i_frames_dropped == 2:
            # msg11 was received and dropped, not aborted
            sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg13)
        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg15)
        sec.testing_allow_next_outgoing(msg=msg18)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg17)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        logger.info("waiting for all i frames to be received ...")
        while ((sec.network_layer.count_i_frames_received -
                sec.network_layer.count_i_frames_dropped) < 5 or
               pri.network_layer.count_i_frames_received < 7):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_2_2_nrm_srej_capability(self):
        """
        B.4.2.2 NRM SREJ capability
        :return:
        """
        ln = "ex_b_4_2_2_nrm_srej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,1"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,2"
        msg7 = b"msg7=I2,0"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=I4,2"
        msg11 = b"msg11=SREJ2"
        msg12 = b"msg12=I3,2"
        msg13 = b"msg13=I2,3"
        msg14 = b"msg14=I4,2"
        msg15 = b"msg15=I5,4"
        msg16 = b"msg16=I5,5"
        msg17 = b"msg17=I6,5"
        msg18 = b"msg18=I6,6"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg9)
        pri.write(addr, msg10)
        pri.write(addr, msg15)
        pri.write(addr, msg17)

        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg12)
        sec.write(addr, msg14)
        sec.write(addr, msg16)
        sec.write(addr, msg18)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([46],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # msg7 is not incoming because it was corrupted and dropped
        sec.testing_allow_next_incoming(msg9)
        # secondary sends REJ2
        sec.testing_allow_next_outgoing(msg=msg11)

        # primary reads REJ2
        pri.testing_allow_next_incoming(msg11)

        sec.testing_allow_next_outgoing(msg=msg12)

        # primary begins retransmissions
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg10)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg12)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg13)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)
        sec.testing_allow_next_outgoing(msg=msg18)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 7 or
               pri.network_layer.count_i_frames_received < 7):
            time.sleep(0.01)

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_3_1_nrm_rej_capability(self):
        """
        B.4.3.1 NRM REJ capability
        :return:
        """
        ln = "ex_b_4_3_1_nrm_rej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_3_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4"
        msg12 = b"msg12=REJ1"
        msg13 = b"msg13=I5,1"
        msg14 = b"msg14=I1,5"
        msg15 = b"msg15=I6,1"
        msg16 = b"msg16=I7,1"
        msg17 = b"msg17=I2,7"
        msg18 = b"msg18=I0,2"
        msg19 = b"msg19=I3,0"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg10)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        # add the remaining message to primary outgoing queue
        pri.write(addr, msg13)
        pri.write(addr, msg15)
        pri.write(addr, msg16)
        pri.write(addr, msg18)

        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg9)
        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # msg12 is REJ1
        sec.testing_allow_next_incoming(msg12)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        pri.testing_allow_next_outgoing(msg=msg16)
        pri.testing_allow_next_incoming(msg14)
        if pri.network_layer.count_i_frames_dropped == 2:
            # msg11 was received and dropped, not aborted
            pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg14)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_outgoing(msg=msg17)
        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_outgoing(msg=msg19)
        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg17)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg19)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               (pri.network_layer.count_i_frames_received -
                pri.network_layer.count_i_frames_dropped) < 4):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_4_3_2_nrm_srej_capability(self):
        """
        B.4.3.2 NRM SREJ capability
        :return:
        """
        ln = "ex_b_4_3_2_nrm_srej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_4_3_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4"
        msg12 = b"msg12=SREJ1"
        msg13 = b"msg13=I5,1"
        msg14 = b"msg14=I1,5"
        msg15 = b"msg15=I6,1"
        msg16 = b"msg16=I4,6"
        msg17 = b"msg17=I7,4"
        msg18 = b"msg18=I0,4"
        msg19 = b"msg19=I5,0"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg10)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)
        sec.write(addr, msg16)
        sec.write(addr, msg19)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        # add the remaining message to primary outgoing queue
        pri.write(addr, msg13)
        pri.write(addr, msg15)
        pri.write(addr, msg17)
        pri.write(addr, msg18)

        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg9)
        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # msg12 is SREJ1
        sec.testing_allow_next_incoming(msg12)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_incoming(msg11)
        pri.testing_allow_next_incoming(msg14)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg17)

        sec.testing_allow_next_outgoing(msg=msg19)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg19, in_msg19)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               pri.network_layer.count_i_frames_received < 4):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_1_1_arm_startup_and_pri_sec_information(self):
        """
        B.5.1.1 ARM start-up procedure and intermittent secondary or primary
        information transfer

        Note: I beleive there is an error with the Pri P-bit usage. The P-bit
        should be sent with Pri I0,1 not I1,2

        :return:
        """
        ln = "ex_b_5_1_1_arm_startup_and_pri_sec_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1P"
        msg6 = b"msg6=I1,2"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msg3)
        sec.write(addr, msg4)
        pri.write(addr, msg5)
        pri.write(addr, msg6)

        sec.testing_allow_next_outgoing()
        sec.testing_allow_next_outgoing()

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_outgoing()

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_outgoing()

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_1_2_arm_startup_and_continuous_pri_sec_information(self):
        """
        B.5.1.2 ARM start-up procedure and continuous primary / secondary
        information transfer
        :return:
        """
        ln = "ex_b_5_1_2_arm_startup_and_continuous_pri_sec_information.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(sec.si.address, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,1F"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,2P"
        msg10 = b"msg10=I4,2"
        msg11 = b"msg11=I3,4F"
        msg12 = b"msg12=I5,3"
        msg13 = b"msg13=I4,5"
        msg14 = b"msg14=I6,4P"

        addr = sec.si.address

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg9, final=True)
        pri.write(addr, msg10)
        pri.write(addr, msg12)
        pri.write(addr, msg14, final=True)

        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg11)
        sec.write(addr, msg13)

        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        pri.testing_allow_next_outgoing(msg=msg14)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 7 or
               pri.network_layer.count_i_frames_received < 5):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_2_1_arm_start_up_cmd_err(self):
        """
        B.5.2.1 ARM start-up command error
        :return:
        """
        ln = "ex_b_5_2_1_abm_start_up_cmd_err.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        # set the error bytes, replace byte 2 with b'\x3e' in the B.SABM message
        pri.network_layer.dll.serial_port.port.replace_bytes([2], [b'\x3e'])

        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        self.assertEqual(operational_mode.ARM,
                         pri.network_layer.operational_mode)
        self.assertEqual(operational_mode.ARM,
                         sec.network_layer.operational_mode)
        self.assertEqual(1,
            sec.network_layer.dll.error_fcs_verification_failure_count[
                FrameFormat.BASIC])

        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        sec.close()
        pri.close()

        logger.info("One FCS failures expected")
        logger.info("done.")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_2_2_arm_rej_capability(self):
        """
        B.5.2.2 ARM REJ capability

        Note: the example has a typo in message 15, "I3,5" sent by the
        Primary should be "I3,3"

        :return:
        """
        ln = "ex_b_5_2_2_arm_rej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        pri.network_layer.delay_pf_bit = True
        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=RR1,F"
        msg6 = b"msg6=I0,1"
        msg7 = b"msg7=I2,0"
        msg8 = b"msg8=I1,1"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=REJ1"
        msg11 = b"msg11=I2,1"
        msg12 = b"msg12=I1,2P"
        msg13 = b"msg13=I2,3"
        msg14 = b"msg14=RR2,F"
        msg15 = b"msg15=I3,3"
        msg16 = b"msg16=I3,3"
        msg17 = b"msg17=I4,3"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg7)
        pri.write(addr, msg9)
        pri.write(addr, msg17)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg11)

        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg5)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        pri.testing_allow_next_incoming(msg10)

        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg12)
        if sec.network_layer.count_i_frames_dropped == 2:
            # msg9 was received and dropped, not aborted
            sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg12)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg14)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.write(addr, msg16)
        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg13)
        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg15)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        logger.info("waiting for all i frames to be received ...")
        while ((sec.network_layer.count_i_frames_received -
                sec.network_layer.count_i_frames_dropped) < 5 or
               pri.network_layer.count_i_frames_received < 4):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_2_3_arm_srej_capability(self):
        """
        B.5.2.3 ARM SREJ capability

        :return:
        """
        ln = "ex_b_5_2_3_arm_srej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_2_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        pri.network_layer.delay_pf_bit = True
        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=RR1,F"
        msg6 = b"msg6=I0,1"
        msg7 = b"msg7=I2,0"
        msg8 = b"msg8=I1,1"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=SREJ1"
        msg11 = b"msg11=I2,1"
        msg12 = b"msg12=I1,2P"
        msg13 = b"msg13=I4,3"
        msg14 = b"msg14=RR4,F"
        msg15 = b"msg15=I5,3"
        msg16 = b"msg16=I3,5"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg4)
        pri.write(addr, msg7)
        pri.write(addr, msg9)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg11)

        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg5)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        pri.write(addr, msg13)
        pri.write(addr, msg15)

        sec.testing_allow_next_incoming(msg9)

        pri.testing_allow_next_incoming(msg10)

        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg12)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_outgoing(msg=msg15)

        sec.write(addr, msg16)
        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        sec.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 4):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_3_1_arm_rej_capability(self):
        """
        B.5.3.1 ARM REJ capability

        This example is incorrect...in order for the Primary's last message,
        "I6,2P", to contain the P-bit it must have received the F-bit in the
        message "I2,5F" (unless it performed a checkpoint time-out, which is
        not indicated for this frame) However, if it received "I2,5F" then
        the message would be "I6,3P" not "I6,2P". Alternatively, the Pri
        could have last received "I1,4" which would generate outgoing message
        "I6,2", not "I6,2P". In our example we have the Pri receive
        "I2,5F" and send "I6,3P"

        :return:
        """
        ln = "ex_b_5_3_1_arm_rej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_3_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,1F"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=I3,3"
        msg11 = b"msg11=REJ1"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=I4,1P"
        msg14 = b"msg14=I1,4"
        msg15 = b"msg15=I5,1"
        msg16 = b"msg16=I2,5F"
        msg17 = b"msg17=I3,5"
        msg18 = b"msg18=I6,2P"
        msg19 = b"msg19=I4,6"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg9)

        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg10)
        sec.write(addr, msg12)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.testing_allow_next_outgoing(msg=msg7)

        pri.write(addr, msg13)
        pri.write(addr, msg15)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg8)

        pri.write(addr, msg18, final=True)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_outgoing(msg=msg10)
        # make sure the secondary sends msg10 before continuing so the REJ1
        # does not cause the secondary to abort msg10 instead of msg12
        while sec.network_layer.count_outgoing < 5:
            time.sleep(0.01)

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        pri.testing_allow_next_incoming(msg10)

        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg11)

        # before sending msg13, make the P-bit expire
        exp = datetime.datetime.now() - datetime.timedelta(
            seconds=pri.network_layer.si.ack_timer_ms/1000.0)
        pri.network_layer._have_pf_bit_time = exp
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_incoming(msg14)
        if pri.network_layer.count_i_frames_dropped == 3:
            # msg12 was received and dropped, not aborted
            pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg14)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        sec.testing_allow_next_outgoing(msg=msg16)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg16)
        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg16)

        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_outgoing(msg=msg19)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg17)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg19)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 7 or
               (pri.network_layer.count_i_frames_received -
                pri.network_layer.count_i_frames_dropped) < 5):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_3_2_arm_srej_capability(self):
        """
        B.5.3.2 ARM SREJ capability

        :return:
        """
        ln = "ex_b_5_3_2_arm_srej_capability.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_3_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        pri.network_layer.delay_pf_bit = True
        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,1F"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=I3,3"
        msg11 = b"msg11=SREJ1,P"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=I4,1"
        msg14 = b"msg14=I5,1"
        msg15 = b"msg15=I1,5F"
        msg16 = b"msg16=I5,5"
        msg17 = b"msg17=I6,5"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3, final=True)
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg9)
        pri.write(addr, msg13)
        pri.write(addr, msg14)
        pri.write(addr, msg17)

        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)
        sec.write(addr, msg10)
        sec.write(addr, msg12)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)

        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_outgoing(msg=msg10)

        # before sending the SREJ, timeout the P-bit. It's freaking
        # impossible to reliably test timeouts without reaching into code
        # like this.
        # to_p = pri.network_layer._have_pf_bit_time
        to_n = (datetime.datetime.now() - datetime.timedelta(
            seconds=(pri.network_layer.si.ack_timer_ms/1000.0) + 1))
        pri.network_layer._have_pf_bit_time = to_n
        pri.testing_allow_next_incoming(msg8)

        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_outgoing(msg=msg12)

        # before reading the SREJ, make sure the outgoing message is not
        # still in the Sec virtual serial port or it will be reset
        sec.flush()
        # write this after the flush, or the flush will block waiting for
        # msg16 to be sent, but testing_allow_next_outgoing(msg16) isn't
        # called until later
        sec.write(addr, msg16)
        # read these before the Sec reads the SREJ or the virtual serial port
        # will drop the last unread message
        pri.testing_allow_next_incoming(msg10)
        pri.testing_allow_next_incoming(msg12)
        sec.testing_allow_next_incoming(msg11)

        pri.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        sec.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg15)

        pri.testing_allow_next_outgoing(msg=msg17)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        pri.testing_allow_next_incoming(msg16)
        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        sec.testing_allow_next_incoming(msg17)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 7 or
               pri.network_layer.count_i_frames_received < 6):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_3_3_arm_pf_recovery_with_tx_errors_in_cmd(self):
        """
        B.5.3.3 ARM P/F bit recovery with transmission errors in cmd frames

        This failed once with rs232

        :return:
        """
        ln = "ex_b_5_3_3_arm_pf_recovery_with_tx_errors_in_cmd.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_3_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I1,1"
        msg7 = b"msg7=I2,1F"
        msg8 = b"msg8=I2,2"
        msg9 = b"msg9=I3,1"
        msg10 = b"msg10=I3,3P"
        msg11 = b"msg11=I4,1"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=I5,1F"
        msg14 = b"msg14=I5,5"
        msg15 = b"msg15=I6,1"
        msg16 = b"msg16=I1,6P"
        msg17 = b"msg17=I7,1"
        msg18 = b"msg18=I2,7"
        msg19 = b"msg19=I0,2F"
        msg20 = b"msg20=I3,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg10)
        pri.write(addr, msg12)
        pri.write(addr, msg14)

        sec.write(addr, msg4)
        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)

        sec.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        pri.testing_allow_next_outgoing(msg=msg10)

        sec.write(addr, msg13)
        sec.write(addr, msg15)

        sec.testing_allow_next_incoming(msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg10)
        sec.testing_allow_next_outgoing(msg=msg13)

        sec.write(addr, msg17)
        sec.write(addr, msg19)

        pri.testing_allow_next_incoming(msg11)
        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg12)
        sec.testing_allow_next_outgoing(msg=msg15)

        # read this before the primary reads I5,1F because the primary will
        # issue an abort and the virtual serial port will delete this message
        # it is in the seconary's incoming buffer
        sec.testing_allow_next_incoming(msg14)

        pri.testing_allow_next_incoming(msg13)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg15)
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg17, in_msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg18)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg19, in_msg19)

        sec.testing_allow_next_incoming(msg20)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg20)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 9):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_5_3_4_arm_pf_recovery_with_tx_errors_in_respnse(self):
        """
        B.5.3.4 ARM P/F bit recovery with transmission errors in response frames

        Note: The message sequence in the example has multiple errors

        1) Sec can not transmit I2,0F because if it returning the P/F bit it
        must have received the Pri message I0,1P. This means the N(R) must
        be 1 so the message must be I2,1F

        2) The P-bit in message I7,3P should be sent in the previous message,
        I6,2, because the Pri received the F-bit from Sec I1,4F,
        prior to sending I6,2 otherwise Pri I6,2 would be I6,1. This causes
        Sec to return the F-bit in message I4,7.
        Alternatively, Pri I6,2 can be changed to I6,1 - this is the
        correction used in this example because it reduces the number of
        changes required to be correct.

        3) Sec message I5,0 must be changed to I5,7 because it has not yet
        received Pri I7,3P, due to missing F-bit and the arrow indicating
        when I7,3P is received in the diagrm.

        :return:
        """
        ln = "ex_b_5_3_4_arm_pf_recovery_with_tx_errors_in_respnse.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_5_3_4_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1P"
        msg6 = b"msg6=I2,1F"
        msg7 = b"msg7=I1,1"
        msg8 = b"msg8=I2,1"
        msg9 = b"msg9=I3,2"
        msg10 = b"msg10=I3,1P"
        msg11 = b"msg11=I4,3"
        msg12 = b"msg12=I4,1"
        msg13 = b"msg13=I1,4F"
        msg14 = b"msg14=I5,1"
        msg15 = b"msg15=I2,5"
        msg16 = b"msg16=I6,1"
        msg17 = b"msg17=I3,6"
        msg18 = b"msg18=I7,3P"
        msg19 = b"msg19=I4,7"
        msg20 = b"msg20=I0,4"
        msg21 = b"msg21=I5,7"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msg3)
        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg9)
        sec.write(addr, msg11)
        sec.write(addr, msg21)

        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg8)
        pri.write(addr, msg10)
        pri.write(addr, msg12)
        pri.write(addr, msg14)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        sec.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg6)
        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.write(addr, msg16)
        pri.write(addr, msg18)
        pri.write(addr, msg20)

        pri.testing_allow_next_incoming(msg9)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(msg11)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_outgoing(msg=msg16)
        pri.testing_allow_next_incoming(msg13)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg13)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg15)
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.testing_allow_next_outgoing(msg=msg21)
        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg19)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg21, in_msg21)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               pri.network_layer.count_i_frames_received < 6):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_1_a_nrm_to_arm_change(self):
        """
        B.6.1.1.a NRM to ARM code change

        :return:
        """
        ln = "ex_b_6_1_1_a_nrm_to_arm_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_1_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter NRM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0P"
        msg6 = b"msg6=I0,3F"
        msg7 = b"msg7=RNR1,P"
        msg8 = b"msg8=RR3,F"
        msg11 = b"msg11=I0,0"
        msg12 = b"msg12=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg5, final=True)

        sec.write(addr, msg6, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg11)
        sec.write(addr, msg12)

        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 3 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_1_b_nrm_to_arm_change(self):
        """
        B.6.1.1.b NRM to ARM code change

        :return:
        """
        ln = "ex_b_6_1_1_b_nrm_to_arm_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_1_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0P"
        msg6 = b"msg6=RR3,F"
        msg7 = b"msg7=RNR0,P"
        msg8 = b"msg8=RR3,F"
        msg11 = b"msg11=I0,0"
        msg12 = b"msg12=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg5, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg11)
        sec.write(addr, msg12)

        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 3 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_1_c_nrm_to_arm_change(self):
        """
        B.6.1.1.c NRM to ARM code change

        :return:
        """
        ln = "ex_b_6_1_1_c_nrm_to_arm_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_1_c_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=RR0,P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I2,0F"
        msg7 = b"msg7=RNR3,P"
        msg8 = b"msg8=RR0,F"
        msg11 = b"msg11=I0,0"
        msg12 = b"msg12=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        sec.write(addr, msg4)
        sec.write(addr, msg5)
        sec.write(addr, msg6, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg11)
        sec.write(addr, msg12)

        in_msg11 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 0 or
               pri.network_layer.count_i_frames_received < 5):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_2_a_nrm_to_arm_tws_mode_change(self):
        """
        B.6.1.2.a NRM to ARM two-way simultaneous mode change

        :return:
        """
        ln = "ex_b_6_1_2_a_nrm_to_arm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_2_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,1"
        msg5 = b"msg5=I1,1"
        msg6 = b"msg6=I1,2"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,2"
        msg11 = b"msg11=RNR4"
        msg12 = b"msg12=I5,3"
        msg13 = b"msg13=RR3,F"
        msg16 = b"msg16=I0,0"
        msg17 = b"msg17=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg6)
        pri.write(addr, msg9)

        sec.write(addr, msg4)
        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg8)
        sec.write(addr, msg10)
        sec.write(addr, msg12)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_outgoing(msg=msg12)

        pri.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_incoming(msg10)
        sec.testing_allow_next_incoming(msg11)

        sec.testing_allow_next_outgoing(msg=msg13)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg16)
        sec.write(addr, msg17)

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 3 or
               pri.network_layer.count_i_frames_received < 6):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_2_b_nrm_to_arm_tws_mode_change(self):
        """
        B.6.1.2.b NRM to ARM two-way simultaneous mode change

        :return:
        """
        ln = "ex_b_6_1_2_b_nrm_to_arm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_2_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0"
        msg6 = b"msg6=RR2,F"
        msg7 = b"msg7=I3,0P"
        msg8 = b"msg8=RR4,F"
        msg9 = b"msg9=RNR0,P"
        msg10 = b"msg10=RR4,F"
        msg13 = b"msg13=I0,0"
        msg14 = b"msg14=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg5)
        pri.write(addr, msg7)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_incoming(msg6)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        sec.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_incoming(msg8)

        pri.testing_allow_next_outgoing(msg=msg9)
        sec.testing_allow_next_incoming(msg9)

        sec.testing_allow_next_outgoing(msg=msg10)
        pri.testing_allow_next_incoming(msg10)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg13)
        sec.write(addr, msg14)

        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 2):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_1_2_c_nrm_to_arm_tws_mode_change(self):
        """
        B.6.1.2.c NRM to ARM two-way simultaneous mode change

        :return:
        """
        ln = "ex_b_6_1_2_c_nrm_to_arm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_1_2_c_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=RR0,P"
        msg4 = b"msg4=I0,0"
        msg5 = b"msg5=I1,0"
        msg6 = b"msg6=I2,0F"
        msg7 = b"msg7=RR2"
        msg8 = b"msg8=RNR3,P"
        msg9 = b"msg9=RR0,F"
        msg12 = b"msg12=I0,0"
        msg13 = b"msg13=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msg4)
        sec.write(addr, msg5)
        sec.write(addr, msg6, final=True)

        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)

        sec.testing_allow_next_incoming(msg3)
        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        sec.testing_allow_next_incoming(msg7)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg8)
        sec.testing_allow_next_incoming(msg8)

        sec.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_incoming(msg9)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.ARM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        sec.write(addr, msg12)
        sec.write(addr, msg13)

        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 0 or
               pri.network_layer.count_i_frames_received < 5):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_2_1_a_arm_to_nrm_mode_change(self):
        """
        B.6.2.1.a Two-way alternate ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_1_a_arm_to_nrm_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_1_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0P"
        msg6 = b"msg6=I0,3F"
        msg7 = b"msg7=RNR1,P"
        msg8 = b"msg8=RR3,F"
        msg11 = b"msg11=I0,0"
        msg12 = b"msg12=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg5, final=True)

        sec.write(addr, msg6, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        pri.write(addr, msg11)
        pri.write(addr, msg12)

        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 5 or
               pri.network_layer.count_i_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_2_1_b_arm_to_nrm_mode_change(self):
        """
        B.6.2.1.b Two-way alternate ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_1_b_arm_to_nrm_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_1_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0P"
        msg6 = b"msg6=RR3,F"
        msg7 = b"msg7=RNR0,P"
        msg8 = b"msg8=RR3,F"
        msg11 = b"msg11=I0,0"
        msg12 = b"msg12=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg5, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        pri.testing_allow_next_incoming(msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg8)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        pri.write(addr, msg11)
        pri.write(addr, msg12)

        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 5 or
               pri.network_layer.count_i_frames_received < 0):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_2_1_c_arm_to_nrm_mode_change(self):
        """
        B.6.2.1.c Two-way alternate ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_1_c_arm_to_nrm_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_1_c_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I2,0"
        msg6 = b"msg6=RNR3,P"
        msg7 = b"msg7=RR0,F"
        msg10 = b"msg10=I0,0"
        msg11 = b"msg11=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msg3)
        sec.write(addr, msg4)
        sec.write(addr, msg5)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        sec.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        # set the Primary to Receive Not Ready so it generates an RNR
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg6)

        sec.testing_allow_next_outgoing(msg=msg7)
        pri.testing_allow_next_incoming(msg7)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        pri.write(addr, msg10)
        pri.write(addr, msg11)

        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 3):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_6_2_2_a_arm_to_nrm_tws_mode_change(self):
        """
        B.6.2.2.a Two-way simultaneous ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_2_a_arm_to_nrm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_2_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I0,1F"
        msg5 = b"msg5=I1,1"
        msg6 = b"msg6=I2,1"
        msg7 = b"msg7=I1,2P"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,2F"
        msg11 = b"msg11=I5,3"
        msg12 = b"msg12=RNR5,P"
        msg13 = b"msg13=RR3,F"
        msg16 = b"msg16=I0,0P"
        msg17 = b"msg17=I1,0"
        msg18 = b"msg18=I0,1"
        msg19 = b"msg19=I1,2"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        sec.write(addr, msg4)
        sec.write(addr, msg5)
        sec.write(addr, msg6)
        pri.write(addr, msg7)
        sec.write(addr, msg8)
        pri.write(addr, msg9)
        sec.write(addr, msg10)
        sec.write(addr, msg11)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        sec.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg12)
        sec.testing_allow_next_incoming(msg12)

        sec.testing_allow_next_outgoing(msg=msg13)
        pri.testing_allow_next_incoming(msg13)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        logger.debug("Q"*80)

        # put the nodes back into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(addr, msg16)
        pri.write(addr, msg17)

        sec.write(addr, msg18)
        sec.write(addr, msg19)

        pri.testing_allow_next_outgoing(msg=msg16)
        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg17)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)
        sec.testing_allow_next_outgoing(msg=msg19)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg19, in_msg19)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 5 or
               pri.network_layer.count_i_frames_received < 7):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(6, -1)))
        return

    def test_ex_b_6_2_2_b_arm_to_nrm_tws_mode_change(self):
        """
        B.6.2.2.b Two-way simultaneous ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_2_b_arm_to_nrm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_2_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=RR1,F"
        msg5 = b"msg5=I1,0P"
        msg6 = b"msg6=RR2,F"
        msg7 = b"msg7=I2,0"
        msg8 = b"msg8=I3,0P"
        msg9 = b"msg9=RR4,F"
        msg10 = b"msg10=RNR0,P"
        msg11 = b"msg11=RR4,F"
        msg14 = b"msg14=I0,0P"
        msg15 = b"msg15=I1,0"
        msg16 = b"msg16=I0,1"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        pri.write(addr, msg3)
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg5)
        pri.write(addr, msg7)
        pri.write(addr, msg8)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_outgoing(msg=msg7)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_incoming(msg6)

        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        sec.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_incoming(msg9)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg10)
        sec.testing_allow_next_incoming(msg10)

        sec.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_incoming(msg11)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        logger.debug("Q"*80)

        # put the nodes back into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(addr, msg14)
        pri.write(addr, msg15)

        sec.write(addr, msg16)

        pri.testing_allow_next_outgoing(msg=msg14)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 6 or
               pri.network_layer.count_i_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(4, -1)))
        return

    def test_ex_b_6_2_2_c_arm_to_nrm_tws_mode_change(self):
        """
        B.6.2.2.c Two-way simultaneous ARM to NRM mode change

        :return:
        """
        ln = "ex_b_6_2_2_c_arm_to_nrm_tws_mode_change.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_6_2_2_c_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_nrm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=RR2"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=RNR3,P"
        msg8 = b"msg8=I3,0"
        msg9 = b"msg9=RR0,F"
        msg12 = b"msg12=I0,0P"
        msg13 = b"msg13=I0,1"
        msg14 = b"msg14=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        sec.write(addr, msg3)
        sec.write(addr, msg4)
        sec.write(addr, msg6)
        sec.write(addr, msg8)

        sec.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_incoming(msg3)
        in_msg3 = pri.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        pri.testing_allow_next_outgoing(msg=msg5)

        sec.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_incoming(msg5)
        sec.testing_allow_next_outgoing(msg=msg8)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        pri.testing_allow_next_outgoing(msg=msg7)
        sec.testing_allow_next_incoming(msg7)

        sec.testing_allow_next_outgoing(msg=msg9)
        pri.testing_allow_next_incoming(msg9)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        pri.system_information.use_operational_mode(operational_mode.NRM)

        logger.debug("="*80)
        # send the request initialization
        res2 = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res2)

        # wait for both stations to enter ARM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        logger.debug("Q"*80)

        # put the nodes back into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")
        pri.write(addr, msg12)
        pri.write(addr, msg14)

        sec.write(addr, msg13)

        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg12)
        in_msg12 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        sec.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 4):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(3, -1)))
        return

    def test_ex_b_7_1_nrm_twa_end_of_operation(self):
        """
        B.7.1 NRM TWA end of operation

        :return:
        """
        ln = "ex_b_7_1_nrm_twa_end_of_operation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_7_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0"
        msg4 = b"msg4=I1,0P"
        msg5 = b"msg5=I0,2"
        msg6 = b"msg6=I1,2F"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4, final=True)
        sec.write(addr, msg5)
        sec.write(addr, msg6, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 2 or
               pri.network_layer.count_i_frames_received < 2 or
               sec.network_layer.count_s_frames_received < 1 or
               pri.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_7_2_nrm_tws_end_of_operation(self):
        """
        B.7.1 NRM TWS end of operation

        :return:
        """
        ln = "ex_b_7_2_nrm_tws_end_of_operation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_7_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I1,1"
        msg7 = b"msg7=I2,1"
        msg8 = b"msg8=I2,2F"
        msg9 = b"msg9=I3,2"
        msg10 = b"msg10=RNR3,P"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg7)
        pri.write(addr, msg9)
        sec.write(addr, msg5)
        sec.write(addr, msg6)
        sec.write(addr, msg8, final=True)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg5)
        sec.testing_allow_next_outgoing(msg=msg6)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg6)
        in_msg6 = pri.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg7)
        in_msg7 = sec.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_incoming(msg8)
        in_msg8 = pri.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        sec.testing_allow_next_incoming(msg9)
        in_msg9 = sec.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        pri.testing_allow_next_outgoing(msg=msg10)
        sec.testing_allow_next_incoming(msg10)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 3 or
               sec.network_layer.count_s_frames_received < 1 or
               pri.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_7_3_arm_twa_end_of_operation(self):
        """
        B.7.1 ARM TWA end of operation

        :return:
        """
        ln = "ex_b_7_3_arm_twa_end_of_operation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_7_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=RR0,P"
        msg4 = b"msg4=I0,0F"
        msg5 = b"msg5=I1,0"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msg4, final=True)
        sec.write(addr, msg5)

        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        sec.testing_allow_next_incoming(msg3)

        sec.testing_allow_next_outgoing(msg=msg4)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 0 or
               pri.network_layer.count_i_frames_received < 2 or
               sec.network_layer.count_s_frames_received < 2 or
               pri.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_7_4_arm_tws_end_of_operation(self):
        """
        B.7.1 ARM TWS end of operation

        :return:
        """
        ln = "ex_b_7_4_arm_tws_end_of_operation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_7_4_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1F"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1P"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I3,4F"
        msg11 = b"msg11=I4,4"
        msg12 = b"msg12=RNR4,P"
        msg13 = b"msg13=RR4,F"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg10)
        sec.write(addr, msg11)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        pri.testing_allow_next_incoming(msg9)
        in_msg9 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # set the Primary to Receive Not Ready so it generates an RNR
        logger.info("*** setting ready_to_receive to False")
        pri.ready_to_receive = False

        sec.testing_allow_next_outgoing(msg=msg11)

        pri.testing_allow_next_outgoing(msg=msg12)
        pri.testing_allow_next_incoming(msg11)

        sec.testing_allow_next_incoming(msg12)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(msg13)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode again")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 4 or
               pri.network_layer.count_i_frames_received < 4 or
               sec.network_layer.count_s_frames_received < 1 or
               pri.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_8_1_1_1_nrm_tws_rej_received_correctly(self):
        """
        B.8.1.1.1 NRM TWS REJ received correctly

        :return:
        """
        ln = "ex_b_8_1_1_1_nrm_tws_rej_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_1_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4"
        msg12 = b"msg12=REJ1"
        msg13 = b"msg13=I4,5"
        msg14 = b"msg14=I5,1"
        msg15 = b"msg15=I1,5"
        msg16 = b"msg16=I6,1"
        msg17 = b"msg17=I2,6"
        msg18 = b"msg18=I7,2"
        msg19 = b"msg19=I3,7"
        msg20 = b"msg20=I0,3"
        msg21 = b"msg21=I4,0"
        msg22 = b"msg22=I1,4"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg10)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)
        sec.write(addr, msg13)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([27],
                                                             [b'\x00'])

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.write(addr, msg14)
        pri.write(addr, msg16)
        pri.write(addr, msg18)
        pri.write(addr, msg20)

        pri.testing_allow_next_incoming(msg9)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(msg11)
        pri.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg13)

        sec.testing_allow_next_incoming(msg12)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg15)
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.write(addr, msg22)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        sec.testing_allow_next_outgoing(msg=msg21)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg19)
        pri.testing_allow_next_outgoing(msg=msg22)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg21)
        in_msg22 = sec.read(blocking=True)
        self.assertEqual(msg22, in_msg22)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 10 or
               pri.network_layer.count_i_frames_received < 5):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_8_1_1_2_nrm_tws_rej_not_received_correctly(self):
        """
        B.8.1.1.2 NRM TWS REJ received not correctly

        :return:
        """
        ln = "ex_b_8_1_1_2_nrm_tws_rej_not_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_1_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter NRM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.NDM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.NDM):
            time.sleep(0.1)

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4"
        msg12 = b"msg12=REJ1"
        msg13 = b"msg13=I4,5"
        msg14 = b"msg14=I5,1"
        msg15 = b"msg15=I5,5"
        msg16 = b"msg16=I6,1"
        msg17 = b"msg17=I6,6"
        msg18 = b"msg18=I7,1"
        msg19 = b"msg19=I7,7"
        msg20 = b"msg20=I0,1"
        msg21 = b"msg21=I1,1"
        msg22 = b"msg22=RR1,F"
        msg23 = b"msg23=I2,1P"
        msg24 = b"msg24=I3,1"
        msg25 = b"msg25=I1,3"
        msg26 = b"msg26=I4,1"
        msg27 = b"msg27=I2,4"
        msg28 = b"msg28=I5,2"
        msg29 = b"msg29=I3,5"
        msg30 = b"msg30=I6,3"
        msg31 = b"msg31=I4,6"
        msg32 = b"msg32=I7,4"
        msg33 = b"msg33=I5,7"
        msg34 = b"msg34=I0,5"
        msg35 = b"msg35=I6,0"
        msg36 = b"msg36=I1,6"
        msg37 = b"msg37=I7,1"
        msg38 = b"msg38=I2,7"
        msg39 = b"msg39=I0,2"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        # configure the serial port to generate a transmission error
        # corrupt Sec I1,2
        sec.network_layer.dll.serial_port.port.replace_bytes([27],
                                                             [b'\x00'])
        # corrupt Pri REJ1
        pri.network_layer.dll.serial_port.port.replace_bytes([86],
                                                             [b'\x00'])

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg10)
        pri.write(addr, msg14)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)
        sec.write(addr, msg13)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg4)
        in_msg4 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg4)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_outgoing(msg=msg10)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)

        pri.write(addr, msg16)
        pri.write(addr, msg18)
        pri.write(addr, msg20)

        pri.testing_allow_next_incoming(msg9)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.write(addr, msg15)
        sec.write(addr, msg17)
        sec.write(addr, msg19)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(msg11)
        pri.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg13)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.write(addr, msg21)
        pri.write(addr, msg23)

        pri.testing_allow_next_incoming(msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        pri.testing_allow_next_incoming(msg19)
        pri.testing_allow_next_outgoing(msg=msg21)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        sec.testing_allow_next_incoming(msg20)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)

        sec.testing_allow_next_outgoing(msg=msg22)

        pri.write(addr, msg24)
        pri.write(addr, msg26)
        pri.write(addr, msg28)

        pri.testing_allow_next_incoming(msg22)
        pri.testing_allow_next_outgoing(msg=msg23)

        pri.testing_allow_next_outgoing(msg=msg24)

        sec.testing_allow_next_incoming(msg21)
        in_msg21 = sec.read(blocking=True)
        self.assertEqual(msg21, in_msg21)
        sec.testing_allow_next_incoming(msg23)
        in_msg23 = sec.read(blocking=True)
        self.assertEqual(msg23, in_msg23)

        sec.testing_allow_next_outgoing(msg=msg25)

        pri.testing_allow_next_outgoing(msg=msg26)

        sec.testing_allow_next_incoming(msg24)
        in_msg24 = sec.read(blocking=True)
        self.assertEqual(msg24, in_msg24)
        sec.testing_allow_next_outgoing(msg=msg27)

        pri.testing_allow_next_incoming(msg25)
        in_msg25 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg25)
        pri.testing_allow_next_outgoing(msg=msg28)

        sec.testing_allow_next_incoming(msg26)
        in_msg26 = sec.read(blocking=True)
        self.assertEqual(msg26, in_msg26)
        sec.testing_allow_next_outgoing(msg=msg29)

        pri.write(addr, msg30)
        pri.write(addr, msg32)

        pri.testing_allow_next_incoming(msg27)
        in_msg27 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg27)
        pri.testing_allow_next_outgoing(msg=msg30)

        sec.testing_allow_next_incoming(msg28)
        in_msg28 = sec.read(blocking=True)
        self.assertEqual(msg28, in_msg28)
        sec.testing_allow_next_outgoing(msg=msg31)

        pri.write(addr, msg34)
        pri.write(addr, msg36)
        pri.write(addr, msg38)
        sec.write(addr, msg39)

        pri.testing_allow_next_incoming(msg29)
        in_msg29 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg29)
        pri.testing_allow_next_outgoing(msg=msg32)

        sec.testing_allow_next_incoming(msg30)
        in_msg30 = sec.read(blocking=True)
        self.assertEqual(msg30, in_msg30)
        sec.testing_allow_next_outgoing(msg=msg33)

        pri.testing_allow_next_incoming(msg31)
        in_msg31 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg31)
        pri.testing_allow_next_outgoing(msg=msg34)

        sec.testing_allow_next_incoming(msg32)
        in_msg32 = sec.read(blocking=True)
        self.assertEqual(msg32, in_msg32)
        sec.testing_allow_next_outgoing(msg=msg35)

        pri.testing_allow_next_incoming(msg33)
        in_msg33 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg33)
        pri.testing_allow_next_outgoing(msg=msg36)

        sec.testing_allow_next_incoming(msg34)
        in_msg34 = sec.read(blocking=True)
        self.assertEqual(msg34, in_msg34)
        sec.testing_allow_next_outgoing(msg=msg37)

        pri.testing_allow_next_incoming(msg35)
        in_msg35 = pri.read(blocking=True)
        self.assertEqual(msg17, in_msg35)
        pri.testing_allow_next_outgoing(msg=msg38)

        sec.testing_allow_next_incoming(msg36)
        in_msg36 = sec.read(blocking=True)
        self.assertEqual(msg36, in_msg36)
        sec.testing_allow_next_outgoing(msg=msg39)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg37 = pri.read(blocking=True)
        self.assertEqual(msg19, in_msg37)
        in_msg38 = sec.read(blocking=True)
        self.assertEqual(msg38, in_msg38)
        in_msg39 = pri.read(blocking=True)
        self.assertEqual(msg39, in_msg39)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 19 or
               pri.network_layer.count_i_frames_received < 9):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_8_1_2_1_arm_tws_rej_received_correctly(self):
        """
        B.8.1.2.1 ARM TWS REJ received correctly

        Note: Frames msga-msgh are not part of the example but are used to
        advance the sequence numbers to the starting values.

        Note 2: Frame "I0',3" has been corrected to include the P-bit "I0',3P"
        returned in message "I2,6F"

        :return:
        """
        ln = "ex_b_8_1_2_1_arm_tws_rej_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_1_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msga = b"msga=I0,0F"
        msgb = b"msgb=I1,0"
        msgc = b"msgc=I2,0"
        msgd = b"msgd=I3,0"
        msge = b"msge=I4,0"
        msgf = b"msgf=I5,0"
        msgg = b"msgg=I6,0"
        msgh = b"msgh=I7,0"
        msg3 = b"msg3=I0,6P"
        msg4 = b"msg4=I0,1F"
        msg5 = b"msg5=I1,7"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1P"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4F"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=REJ1"
        msg14 = b"msg14=I5,1P"
        msg15 = b"msg15=I1,5"
        msg16 = b"msg16=I6,1"
        msg17 = b"msg17=I2,6F"
        msg18 = b"msg18=I7,2"
        msg19 = b"msg19=I3,7"
        msg20 = b"msg20=I0,3P"
        msg21 = b"msg21=I4,0"
        msg22 = b"msg22=I1,4"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([148],
                                                             [b'\x00'])

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msga)
        sec.write(addr, msgb)
        sec.write(addr, msgc)
        sec.write(addr, msgd)
        sec.write(addr, msge)
        sec.write(addr, msgf)

        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        pri.testing_allow_next_outgoing()
        sec.testing_allow_next_incoming()

        sec.testing_allow_next_outgoing(msg=msga)
        pri.testing_allow_next_incoming(msga)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgb)
        pri.testing_allow_next_incoming(msgb)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgc)
        pri.testing_allow_next_incoming(msgc)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgd)
        pri.testing_allow_next_incoming(msgd)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msge)
        pri.testing_allow_next_incoming(msge)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgf)
        pri.testing_allow_next_incoming(msgf)
        _ = pri.read(blocking=True)

        sec.write(addr, msgg)

        pri.testing_allow_next_outgoing(msg=b"RR6")
        sec.testing_allow_next_incoming(b"RR6")

        pri.write(addr, msg3)
        pri.write(addr, msg5)
        pri.write(addr, msg6)

        sec.write(addr, msgh)
        sec.write(addr, msg4, final=True)

        sec.testing_allow_next_outgoing(msg=msgg)
        sec.testing_allow_next_outgoing(msg=msgh)

        pri.testing_allow_next_outgoing(msg=msg3)

        pri.testing_allow_next_incoming(msgg)
        _ = pri.read(blocking=True)

        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)

        pri.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msgh)
        _ = pri.read(blocking=True)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        pri.write(addr, msg8)
        pri.write(addr, msg10)
        pri.write(addr, msg14)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg7)
        # pri does not receive msg7

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg9)
        # pri drops msg9

        sec.write(addr, msg12)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)
        sec.testing_allow_next_outgoing(msg=msg12)

        pri.testing_allow_next_outgoing(msg=msg13)

        pri.write(addr, msg16)
        pri.write(addr, msg18)
        pri.write(addr, msg20)
        pri.write(addr, msg22)

        pri.testing_allow_next_incoming(msg11)
        # pri drops msg11
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        pri.testing_allow_next_incoming(msg12)
        # pri drops msg12

        sec.testing_allow_next_incoming(msg13)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg15)
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        sec.testing_allow_next_outgoing(msg=msg21)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg19)
        pri.testing_allow_next_outgoing(msg=msg22)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg21)
        in_msg22 = sec.read(blocking=True)
        self.assertEqual(msg22, in_msg22)

        logger.info("waiting for all i frames to be received ...")
        while sec.network_layer.count_i_frames_received < 10:
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(12, -1)))
        return

    def test_ex_b_8_1_2_2_arm_tws_rej_not_received_correctly(self):
        """
        B.8.1.2.2 ARM TWS REJ received not correctly

        Note: Frames msga-msgh are not part of the example but are used to
        advance the sequence numbers to the starting values.

        :return:
        """
        ln = "ex_b_8_1_2_2_arm_tws_rej_not_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_1_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_2_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msga = b"msga=I0,0F"
        msgb = b"msgb=I1,0"
        msgc = b"msgc=I2,0"
        msgd = b"msgd=I3,0"
        msge = b"msge=I4,0"
        msgf = b"msgf=I5,0"
        msgg = b"msgg=I6,0"
        msgh = b"msgh=I7,0"
        msg3 = b"msg3=I0,6P"
        msg4 = b"msg4=I0,1F"
        msg5 = b"msg5=I1,7"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,2"
        msg8 = b"msg8=I3,1P"
        msg9 = b"msg9=I2,3"
        msg10 = b"msg10=I4,1"
        msg11 = b"msg11=I3,4F"
        msg12 = b"msg12=I4,4"
        msg13 = b"msg13=REJ1"
        msg14 = b"msg14=I5,1P"
        msg15 = b"msg15=I5,5"
        msg16 = b"msg16=I6,1"
        msg17 = b"msg17=I1,6F"
        msg18 = b"msg18=I7,1"
        msg19 = b"msg19=I2,7"
        msg20 = b"msg20=I0,2P"
        msg21 = b"msg21=I3,0"
        msg22 = b"msg22=I1,3"
        msg23 = b"msg23=I4,1F"
        msg24 = b"msg24=I5,2"

        logger.debug("P" * 80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([148],
                                                             [b'\x00'])
        pri.network_layer.dll.serial_port.port.replace_bytes([98],
                                                             [b'\x00'])

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        sec.write(addr, msga)
        sec.write(addr, msgb)
        sec.write(addr, msgc)
        sec.write(addr, msgd)
        sec.write(addr, msge)
        sec.write(addr, msgf)

        while pri.ready() != pri.SUCCESS:
            time.sleep(0.01)

        pri.testing_allow_next_outgoing()
        sec.testing_allow_next_incoming()

        sec.testing_allow_next_outgoing(msg=msga)
        pri.testing_allow_next_incoming(msga)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgb)
        pri.testing_allow_next_incoming(msgb)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgc)
        pri.testing_allow_next_incoming(msgc)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgd)
        pri.testing_allow_next_incoming(msgd)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msge)
        pri.testing_allow_next_incoming(msge)
        _ = pri.read(blocking=True)

        sec.testing_allow_next_outgoing(msg=msgf)
        pri.testing_allow_next_incoming(msgf)
        _ = pri.read(blocking=True)

        sec.write(addr, msgg)

        pri.testing_allow_next_outgoing(msg=b"RR6")
        sec.testing_allow_next_incoming(b"RR6")

        pri.write(addr, msg3)
        pri.write(addr, msg5)
        pri.write(addr, msg6)

        sec.write(addr, msgh)
        sec.write(addr, msg4, final=True)

        sec.testing_allow_next_outgoing(msg=msgg)
        sec.testing_allow_next_outgoing(msg=msgh)

        pri.testing_allow_next_outgoing(msg=msg3)

        pri.testing_allow_next_incoming(msgg)
        _ = pri.read(blocking=True)

        sec.write(addr, msg7)
        sec.write(addr, msg9)
        sec.write(addr, msg11)

        pri.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_incoming(msgh)
        _ = pri.read(blocking=True)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        pri.write(addr, msg8)
        pri.write(addr, msg10)
        pri.write(addr, msg14)

        sec.testing_allow_next_outgoing(msg=msg4)
        pri.testing_allow_next_incoming(msg4)
        in_msg4 = pri.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        sec.testing_allow_next_incoming(msg5)
        in_msg5 = sec.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        sec.testing_allow_next_outgoing(msg=msg7)
        # pri does not receive msg7

        sec.testing_allow_next_incoming(msg6)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg9)
        # pri drops msg9

        sec.write(addr, msg12)
        sec.write(addr, msg15)

        sec.testing_allow_next_incoming(msg8)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        sec.testing_allow_next_outgoing(msg=msg11)
        sec.testing_allow_next_outgoing(msg=msg12)

        pri.testing_allow_next_outgoing(msg=msg13)
        # msg13 is corrupted and not received by Sec

        pri.write(addr, msg16)
        pri.write(addr, msg18)
        pri.write(addr, msg20)
        pri.write(addr, msg22)

        pri.testing_allow_next_incoming(msg11)
        # pri drops msg11
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_incoming(msg10)
        in_msg10 = sec.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        pri.testing_allow_next_incoming(msg12)
        # pri drops msg12

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        sec.testing_allow_next_outgoing(msg=msg17)

        pri.testing_allow_next_incoming(msg15)
        # pri drops msg15
        pri.testing_allow_next_outgoing(msg=msg18)

        sec.testing_allow_next_incoming(msg16)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg17)
        in_msg17 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg17)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.testing_allow_next_incoming(msg18)
        in_msg18 = sec.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        sec.testing_allow_next_outgoing(msg=msg21)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg9, in_msg19)
        pri.testing_allow_next_outgoing(msg=msg22)

        sec.testing_allow_next_incoming(msg20)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        sec.testing_allow_next_outgoing(msg=msg23)

        sec.testing_allow_next_incoming(msg22)
        in_msg22 = sec.read(blocking=True)
        self.assertEqual(msg22, in_msg22)
        sec.testing_allow_next_outgoing(msg=msg24)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg11, in_msg21)
        in_msg23 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg23)
        in_msg24 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg24)

        logger.info("waiting for all i frames to be received ...")
        while sec.network_layer.count_i_frames_received < 10:
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("." * 80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(12, -1)))
        return

    def test_ex_b_8_2_1_1_nrm_tws_srej_received_correctly(self):
        """
        B.8.2.1.1 NRM TWS SREJ received correctly

        :return:
        """
        ln = "ex_b_8_2_1_1_nrm_tws_srej_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_2_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([25],
                                                             [b'\x00'])

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,1"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=SREJ1"
        msg10 = b"msg10=I2,1"
        msg11 = b"msg11=I1,2"
        msg12 = b"msg12=I3,1"
        msg13 = b"msg13=I4,3"
        msg14 = b"msg14=I4,4"
        msg15 = b"msg15=I5,4"
        msg16 = b"msg16=I5,5"
        msg17 = b"msg17=I6,5"
        msg18 = b"msg18=I6,6"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg13)
        pri.write(addr, msg15)
        pri.write(addr, msg17)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg10)
        sec.write(addr, msg12)
        sec.write(addr, msg14)
        sec.write(addr, msg16)
        sec.write(addr, msg18)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        sec.testing_allow_next_outgoing(msg=msg5)

        pri.testing_allow_next_outgoing(msg=msg6)

        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)

        pri.testing_allow_next_outgoing(msg=msg8)
        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        sec.testing_allow_next_incoming(msg6)
        sec.testing_allow_next_outgoing(msg=msg9)

        pri.testing_allow_next_incoming(msg9)

        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg8)

        sec.testing_allow_next_outgoing(msg=msg12)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg11)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        sec.testing_allow_next_outgoing(msg=msg14)

        pri.testing_allow_next_incoming(msg12)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        pri.testing_allow_next_outgoing(msg=msg17)

        sec.testing_allow_next_incoming(msg15)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)
        sec.testing_allow_next_outgoing(msg=msg18)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 7 or
               pri.network_layer.count_i_frames_received < 7):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_8_2_1_2_nrm_tws_srej_not_received_correctly(self):
        """
        B.8.2.1.2 NRM TWS SREJ not received correctly

        :return:
        """
        ln = "ex_b_8_2_1_2_nrm_tws_srej_not_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_2_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_nrm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([26],
                                                             [b'\x00'])
        # configure the serial port to generate a transmission error
        sec.network_layer.dll.serial_port.port.replace_bytes([39],
                                                             [b'\x00'])

        msg3 = b"msg3=I0,0P"
        msg4 = b"msg4=I1,0"
        msg5 = b"msg5=I0,1"
        msg6 = b"msg6=I2,0"
        msg7 = b"msg7=I1,1"
        msg8 = b"msg8=I3,1"
        msg9 = b"msg9=SREJ1"
        msg10 = b"msg10=I2,1"
        msg11 = b"msg11=I4,2"
        msg12 = b"msg12=I3,1"
        msg13 = b"msg13=I5,3"
        msg14 = b"msg14=I4,1"
        msg15 = b"msg15=I6,4"
        msg16 = b"msg16=I5,1"
        msg17 = b"msg17=I7,5"
        msg18 = b"msg18=I6,1"
        msg19 = b"msg19=I7,1"
        msg20 = b"msg20=I0,1"
        msg21 = b"msg21=I1,1"
        msg22 = b"msg22=I2,1"
        msg23 = b"msg23=I3,1"
        msg24 = b"msg24=SREJ1,F"
        msg25 = b"msg25=I1,4P"
        msg26 = b"msg26=I4,0"
        msg27 = b"msg27=I5,0"
        msg28 = b"msg28=I0,5"
        msg29 = b"msg29=I6,1"
        msg30 = b"msg30=I7,1"
        msg31 = b"msg31=I0,1"

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg3)
        pri.write(addr, msg4)
        pri.write(addr, msg6)
        pri.write(addr, msg8)
        pri.write(addr, msg11)
        pri.write(addr, msg13)
        pri.write(addr, msg15)

        sec.write(addr, msg5)
        sec.write(addr, msg7)
        sec.write(addr, msg10)
        sec.write(addr, msg12)
        sec.write(addr, msg14)
        sec.write(addr, msg16)
        sec.write(addr, msg18)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        pri.testing_allow_next_outgoing(msg=msg3)
        pri.testing_allow_next_outgoing(msg=msg4)

        sec.testing_allow_next_incoming(msg3)
        in_msg3 = sec.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        sec.testing_allow_next_outgoing(msg=msg5)
        pri.testing_allow_next_outgoing(msg=msg6)
        sec.testing_allow_next_outgoing(msg=msg7)

        pri.testing_allow_next_incoming(msg5)
        in_msg5 = pri.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        pri.testing_allow_next_outgoing(msg=msg8)

        sec.testing_allow_next_incoming(msg6)
        sec.testing_allow_next_outgoing(msg=msg9)
        # msg9 is corrupted
        sec.testing_allow_next_outgoing(msg=msg10)

        pri.testing_allow_next_incoming(msg7)
        in_msg7 = pri.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        pri.testing_allow_next_outgoing(msg=msg11)

        sec.testing_allow_next_incoming(msg8)
        sec.testing_allow_next_outgoing(msg=msg12)

        pri.testing_allow_next_incoming(msg10)
        in_msg10 = pri.read(blocking=True)
        self.assertEqual(msg10, in_msg10)
        pri.testing_allow_next_outgoing(msg=msg13)

        sec.testing_allow_next_incoming(msg11)
        sec.testing_allow_next_outgoing(msg=msg14)
        pri.write(addr, msg17)
        pri.write(addr, msg28)

        pri.testing_allow_next_incoming(msg12)
        in_msg12 = pri.read(blocking=True)
        self.assertEqual(msg12, in_msg12)
        pri.testing_allow_next_outgoing(msg=msg15)

        sec.testing_allow_next_incoming(msg13)
        sec.testing_allow_next_outgoing(msg=msg16)

        pri.testing_allow_next_incoming(msg14)
        in_msg14 = pri.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        pri.testing_allow_next_outgoing(msg=msg17)

        sec.write(addr, msg19)
        sec.write(addr, msg20)
        sec.write(addr, msg21)
        sec.write(addr, msg22)

        sec.testing_allow_next_incoming(msg15)
        sec.testing_allow_next_outgoing(msg=msg18)

        pri.testing_allow_next_incoming(msg16)
        in_msg16 = pri.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        sec.testing_allow_next_incoming(msg17)
        sec.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg18)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)

        sec.testing_allow_next_outgoing(msg=msg20)

        pri.testing_allow_next_incoming(msg19)
        in_msg19 = pri.read(blocking=True)
        self.assertEqual(msg19, in_msg19)

        sec.testing_allow_next_outgoing(msg=msg21)

        pri.testing_allow_next_incoming(msg20)
        in_msg20 = pri.read(blocking=True)
        self.assertEqual(msg20, in_msg20)

        sec.write(addr, msg23)
        sec.write(addr, msg26)

        sec.testing_allow_next_outgoing(msg=msg22)

        pri.testing_allow_next_incoming(msg21)
        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg21, in_msg21)

        sec.testing_allow_next_outgoing(msg=msg23)

        pri.testing_allow_next_incoming(msg22)
        in_msg22 = pri.read(blocking=True)
        self.assertEqual(msg22, in_msg22)

        sec.testing_allow_next_outgoing(msg=msg24)

        pri.testing_allow_next_incoming(msg23)
        in_msg23 = pri.read(blocking=True)
        self.assertEqual(msg23, in_msg23)
        pri.testing_allow_next_incoming(msg24)

        pri.testing_allow_next_outgoing(msg=msg25)

        sec.testing_allow_next_incoming(msg25)
        in_msg25 = sec.read(blocking=True)
        self.assertEqual(msg4, in_msg25)
        in_msg6 = sec.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        in_msg8 = sec.read(blocking=True)
        self.assertEqual(msg8, in_msg8)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        in_msg13 = sec.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        in_msg15 = sec.read(blocking=True)
        self.assertEqual(msg15, in_msg15)
        in_msg17 = sec.read(blocking=True)
        self.assertEqual(msg17, in_msg17)

        sec.write(addr, msg27)
        sec.write(addr, msg29)
        sec.write(addr, msg30)
        sec.write(addr, msg31)

        sec.testing_allow_next_outgoing(msg=msg26)
        sec.testing_allow_next_outgoing(msg=msg27)

        pri.testing_allow_next_incoming(msg26)
        in_msg26 = pri.read(blocking=True)
        self.assertEqual(msg26, in_msg26)
        pri.testing_allow_next_outgoing(msg=msg28)

        sec.testing_allow_next_incoming(msg28)
        in_msg28 = sec.read(blocking=True)
        self.assertEqual(msg28, in_msg28)

        sec.testing_allow_next_outgoing(msg=msg29)

        pri.testing_allow_next_incoming(msg27)
        in_msg27 = pri.read(blocking=True)
        self.assertEqual(msg27, in_msg27)

        sec.testing_allow_next_outgoing(msg=msg30)

        pri.testing_allow_next_incoming(msg29)
        in_msg29 = pri.read(blocking=True)
        self.assertEqual(msg29, in_msg29)

        sec.testing_allow_next_outgoing(msg=msg31)

        pri.testing_allow_next_incoming(msg30)
        in_msg30 = pri.read(blocking=True)
        self.assertEqual(msg30, in_msg30)
        pri.testing_allow_next_incoming(msg31)
        in_msg31 = pri.read(blocking=True)
        self.assertEqual(msg31, in_msg31)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               pri.network_layer.count_i_frames_received < 17):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_8_2_2_1_arm_tws_srej_received_correctly(self):
        """
        B.8.2.2.1 ARM TWS SREJ received correctly

        Note: Secondary message "I2,4" must be "I2,1" and "I3,1F" must be
        "I3,4F". When to secondary receives the P bit after sending the SREJ,
        it must wait to receive one more frame before it can conclude the
        SREJ was not received correctly. 5.6.2.3.1 Single SREJ recovery,
        paragraph 3.

        :return:
        """
        ln = "ex_b_8_2_2_1_arm_tws_srej_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_2_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg11 = b"msg11=I0,7P"
        msg12 = b"msg12=I1,7"
        msg13 = b"msg13=I0,1F"
        msg14 = b"msg14=I2,0"
        msg15 = b"msg15=I1,1"
        msg16 = b"msg16=I3,1P"
        msg17 = b"msg17=SREJ1"
        msg18 = b"msg18=I2,1"
        msg19 = b"msg19=I1,2"
        msg20 = b"msg20=I4,3"
        msg21 = b"msg21=I3,1F"
        msg22 = b"msg22=I4,4"
        msg23 = b"msg23=I5,4P"
        msg24 = b"msg24=I6,4"
        msg25 = b"msg25=I7,4"
        msg26 = b"msg26=I5,7F"
        msg27 = b"msg27=I0,5"
        msg28 = b"msg28=I1,5"
        msg29 = b"msg29=I6,1"

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([37],
                                                             [b'\x00'])

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # advance Sec sequence number to 6
        sec.write(addr, b"0")
        sec.testing_allow_next_outgoing(msg=b"0")
        pri.testing_allow_next_incoming(b"0")
        _ = pri.read(blocking=True)
        sec.write(addr, b"1")
        sec.testing_allow_next_outgoing(msg=b"1")
        pri.testing_allow_next_incoming(b"1")
        _ = pri.read(blocking=True)
        sec.write(addr, b"2")
        sec.testing_allow_next_outgoing(msg=b"2")
        pri.testing_allow_next_incoming(b"2")
        _ = pri.read(blocking=True)
        sec.write(addr, b"3")
        sec.testing_allow_next_outgoing(msg=b"3")
        pri.testing_allow_next_incoming(b"3")
        _ = pri.read(blocking=True)
        sec.write(addr, b"4")
        sec.testing_allow_next_outgoing(msg=b"4")
        pri.testing_allow_next_incoming(b"4")
        _ = pri.read(blocking=True)
        sec.write(addr, b"5")
        sec.testing_allow_next_outgoing(msg=b"5")

        pri.testing_allow_next_outgoing(msg=b"RR5")
        sec.testing_allow_next_incoming(b"RR5")

        pri.testing_allow_next_incoming(b"5")
        _ = pri.read(blocking=True)
        sec.write(addr, b"6")
        sec.testing_allow_next_outgoing(msg=b"6")
        pri.testing_allow_next_incoming(b"6")
        _ = pri.read(blocking=True)

        pri.testing_allow_next_outgoing(msg=b"RR7")
        sec.testing_allow_next_incoming(b"RR7")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg11)
        pri.write(addr, msg12)
        pri.write(addr, msg14)
        pri.write(addr, msg16)
        pri.write(addr, msg20)
        pri.write(addr, msg23)

        sec.write(addr, b"7")
        sec.write(addr, msg13)
        sec.write(addr, msg15)
        sec.write(addr, msg18)
        sec.write(addr, msg21)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        sec.testing_allow_next_outgoing(msg=b"7")

        pri.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(b"7")
        _ = pri.read(blocking=True)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_incoming(msg13)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)

        sec.testing_allow_next_outgoing(msg=msg17)
        sec.testing_allow_next_outgoing(msg=msg18)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_incoming(msg16)

        pri.testing_allow_next_incoming(msg17)
        pri.testing_allow_next_outgoing(msg=msg19)

        pri.testing_allow_next_incoming(msg18)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.write(addr, msg22)
        sec.write(addr, msg26)
        sec.write(addr, msg29)

        sec.testing_allow_next_incoming(msg19)
        in_msg19 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg19)
        sec.testing_allow_next_outgoing(msg=msg21)

        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        sec.testing_allow_next_outgoing(msg=msg22)

        pri.write(addr, msg24)
        pri.write(addr, msg25)
        pri.write(addr, msg27)

        pri.testing_allow_next_incoming(msg21)
        in_msg21 = pri.read(blocking=True)
        self.assertEqual(msg21, in_msg21)
        pri.testing_allow_next_outgoing(msg=msg23)

        pri.testing_allow_next_outgoing(msg=msg24)

        pri.write(addr, msg28)

        pri.testing_allow_next_outgoing(msg=msg25)

        sec.testing_allow_next_incoming(msg20)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        sec.testing_allow_next_incoming(msg23)
        in_msg23 = sec.read(blocking=True)
        self.assertEqual(msg23, in_msg23)
        sec.testing_allow_next_incoming(msg24)
        in_msg24 = sec.read(blocking=True)
        self.assertEqual(msg24, in_msg24)

        sec.testing_allow_next_outgoing(msg=msg26)

        pri.testing_allow_next_incoming(msg22)
        in_msg22 = pri.read(blocking=True)
        self.assertEqual(msg22, in_msg22)
        pri.testing_allow_next_outgoing(msg=msg27)

        pri.testing_allow_next_outgoing(msg=msg28)

        sec.testing_allow_next_incoming(msg25)
        in_msg25 = sec.read(blocking=True)
        self.assertEqual(msg25, in_msg25)
        sec.testing_allow_next_incoming(msg27)
        in_msg27 = sec.read(blocking=True)
        self.assertEqual(msg27, in_msg27)
        sec.testing_allow_next_outgoing(msg=msg29)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg26 = pri.read(blocking=True)
        self.assertEqual(msg26, in_msg26)
        in_msg28 = sec.read(blocking=True)
        self.assertEqual(msg28, in_msg28)
        in_msg29 = pri.read(blocking=True)
        self.assertEqual(msg29, in_msg29)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 10 or
               pri.network_layer.count_i_frames_received < 15):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(12, -1)))
        return

    def test_ex_b_8_2_2_2_arm_tws_srej_not_received_correctly(self):
        """
        B.8.2.2.2 ARM TWS SREJ not received correctly

        Note: Secondary frame "I7,1" must be "I7,0". Also Pri last frame
        "I0',6" would be "I0',6P"

        :return:
        """
        ln = "ex_b_8_2_2_2_arm_tws_srej_not_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_2_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg11 = b"msg11=I0,7P"
        msg12 = b"msg12=I1,7"
        msg13 = b"msg13=I0,1F"
        msg14 = b"msg14=I2,0"
        msg15 = b"msg15=I1,1"
        msg16 = b"msg16=I3,1P"
        msg17 = b"msg17=SREJ1"
        msg18 = b"msg18=I2,1"
        msg19 = b"msg19=I4,2"
        msg20 = b"msg20=I5,2"
        msg21 = b"msg21=SREJ1,F"
        msg22 = b"msg22=I3,1"
        msg23 = b"msg23=I1,3P"
        msg24 = b"msg24=I4,1"
        msg25 = b"msg25=I6,4"
        msg26 = b"msg26=I5,6F"
        msg27 = b"msg27=I7,5"
        msg28 = b"msg28=I6,7"
        msg29 = b"msg29=I0,6P"

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([37],
                                                             [b'\x00'])
        sec.network_layer.dll.serial_port.port.replace_bytes([98],
                                                             [b'\x00'])

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # advance Sec sequence number to 6
        sec.write(addr, b"0")
        sec.testing_allow_next_outgoing(msg=b"0")
        pri.testing_allow_next_incoming(b"0")
        _ = pri.read(blocking=True)
        sec.write(addr, b"1")
        sec.testing_allow_next_outgoing(msg=b"1")
        pri.testing_allow_next_incoming(b"1")
        _ = pri.read(blocking=True)
        sec.write(addr, b"2")
        sec.testing_allow_next_outgoing(msg=b"2")
        pri.testing_allow_next_incoming(b"2")
        _ = pri.read(blocking=True)
        sec.write(addr, b"3")
        sec.testing_allow_next_outgoing(msg=b"3")
        pri.testing_allow_next_incoming(b"3")
        _ = pri.read(blocking=True)
        sec.write(addr, b"4")
        sec.testing_allow_next_outgoing(msg=b"4")
        pri.testing_allow_next_incoming(b"4")
        _ = pri.read(blocking=True)
        sec.write(addr, b"5")
        sec.testing_allow_next_outgoing(msg=b"5")

        pri.testing_allow_next_outgoing(msg=b"RR5")
        sec.testing_allow_next_incoming(b"RR5")

        pri.testing_allow_next_incoming(b"5")
        _ = pri.read(blocking=True)
        sec.write(addr, b"6")
        sec.testing_allow_next_outgoing(msg=b"6")
        pri.testing_allow_next_incoming(b"6")
        _ = pri.read(blocking=True)

        pri.testing_allow_next_outgoing(msg=b"RR7")
        sec.testing_allow_next_incoming(b"RR7")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg11)
        pri.write(addr, msg12)
        pri.write(addr, msg14)
        pri.write(addr, msg16)
        pri.write(addr, msg19)
        pri.write(addr, msg20)

        sec.write(addr, b"7")
        sec.write(addr, msg13)
        sec.write(addr, msg15)
        sec.write(addr, msg18)
        sec.write(addr, msg22)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        sec.testing_allow_next_outgoing(msg=b"7")

        pri.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(b"7")
        _ = pri.read(blocking=True)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_incoming(msg13)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)

        sec.testing_allow_next_outgoing(msg=msg17)
        sec.testing_allow_next_outgoing(msg=msg18)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_incoming(msg16)

        pri.testing_allow_next_outgoing(msg=msg19)

        pri.write(addr, msg25)
        pri.write(addr, msg27)

        pri.testing_allow_next_outgoing(msg=msg20)

        sec.write(addr, msg24)
        sec.write(addr, msg26)
        sec.write(addr, msg28)

        sec.testing_allow_next_incoming(msg19)
        sec.testing_allow_next_incoming(msg20)
        sec.testing_allow_next_outgoing(msg=msg21)

        sec.testing_allow_next_outgoing(msg=msg22)

        pri.testing_allow_next_incoming(msg18)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        pri.testing_allow_next_incoming(msg21)
        pri.testing_allow_next_outgoing(msg=msg23)

        sec.testing_allow_next_outgoing(msg=msg24)

        pri.testing_allow_next_incoming(msg22)
        in_msg22 = pri.read(blocking=True)
        self.assertEqual(msg22, in_msg22)
        pri.testing_allow_next_outgoing(msg=msg25)

        sec.testing_allow_next_incoming(msg23)
        in_msg23 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg23)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg19 = sec.read(blocking=True)
        self.assertEqual(msg19, in_msg19)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        sec.testing_allow_next_outgoing(msg=msg26)

        pri.write(addr, msg29)

        pri.testing_allow_next_incoming(msg24)
        in_msg24 = pri.read(blocking=True)
        self.assertEqual(msg24, in_msg24)
        pri.testing_allow_next_outgoing(msg=msg27)

        sec.testing_allow_next_incoming(msg25)
        in_msg25 = sec.read(blocking=True)
        self.assertEqual(msg25, in_msg25)
        sec.testing_allow_next_outgoing(msg=msg28)

        pri.testing_allow_next_incoming(msg26)
        in_msg26 = pri.read(blocking=True)
        self.assertEqual(msg26, in_msg26)
        pri.testing_allow_next_outgoing(msg=msg29)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg27 = sec.read(blocking=True)
        self.assertEqual(msg27, in_msg27)
        in_msg28 = pri.read(blocking=True)
        self.assertEqual(msg28, in_msg28)
        in_msg29 = sec.read(blocking=True)
        self.assertEqual(msg29, in_msg29)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               pri.network_layer.count_i_frames_received < 15):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(11, -1)))
        return

    def test_ex_b_8_2_2_3_arm_tws_second_srej_not_received_correctly(self):
        """
        B.8.2.2.3 ARM TWS second SREJ not received correctly

        Note: Sec initial message "I7,1" is corrected to "I7,0", also Sec
        last message, "I7,0" should be "I7,0F"

        Note: Pri last message "I0',6" should be "I0',0P" and sent after
        receiving Sec last message, "I7,0F". This is because Pri's modulo
        count is exhausted until Pri receives "I7,0F" from Sec
        which acknowledges the previous 8 messages.

        :return:
        """
        ln = "ex_b_8_2_2_3_arm_tws_second_srej_not_received_correctly.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_8_2_2_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_arm_tws_opt_31_2.yml")

        pri, sec = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        addr = sec.si.address

        logger.debug("="*80)
        # send the request initialization
        res = pri.setup_data_link(addr, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (pri.get_data_link_status() == operational_mode.IM or
               pri.get_data_link_status() == operational_mode.ADM or
               sec.get_data_link_status() == operational_mode.IM or
               sec.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        msg11 = b"msg11=I0,7P"
        msg12 = b"msg12=I1,7"
        msg13 = b"msg13=I0,1F"
        msg14 = b"msg14=I2,0"
        msg15 = b"msg15=I1,1"
        msg16 = b"msg16=I3,1P"
        msg17 = b"msg17=SREJ1"
        msg18 = b"msg18=I2,1"
        msg19 = b"msg19=I4,2"
        msg20 = b"msg20=I5,3"
        msg21 = b"msg21=SREJ1,F"
        msg22 = b"msg22=I3,1"
        msg23 = b"msg23=I6,3P"
        msg24 = b"msg24=I4,1"
        msg25 = b"msg25=I7,4"
        msg26 = b"msg26=SREJ1,F"
        msg27 = b"msg27=I5,1"
        msg28 = b"msg28=I1,5P"
        msg29 = b"msg29=I6,1"
        msg30 = b"msg30=I0,0P"
        msg31 = b"msg31=I7,0F"

        # configure the serial port to generate a transmission error
        pri.network_layer.dll.serial_port.port.replace_bytes([37],
                                                             [b'\x00'])
        sec.network_layer.dll.serial_port.port.replace_bytes([98, 120],
                                                             [b'\x00', b'\x00'])

        logger.debug("P"*80)
        # put the nodes into testing mode
        testing_initialize_variables(pri, sec)

        logger.debug("writing ...")

        # advance Sec sequence number to 6
        sec.write(addr, b"0")
        sec.testing_allow_next_outgoing(msg=b"0")
        pri.testing_allow_next_incoming(b"0")
        _ = pri.read(blocking=True)
        sec.write(addr, b"1")
        sec.testing_allow_next_outgoing(msg=b"1")
        pri.testing_allow_next_incoming(b"1")
        _ = pri.read(blocking=True)
        sec.write(addr, b"2")
        sec.testing_allow_next_outgoing(msg=b"2")
        pri.testing_allow_next_incoming(b"2")
        _ = pri.read(blocking=True)
        sec.write(addr, b"3")
        sec.testing_allow_next_outgoing(msg=b"3")
        pri.testing_allow_next_incoming(b"3")
        _ = pri.read(blocking=True)
        sec.write(addr, b"4")
        sec.testing_allow_next_outgoing(msg=b"4")
        pri.testing_allow_next_incoming(b"4")
        _ = pri.read(blocking=True)
        sec.write(addr, b"5")
        sec.testing_allow_next_outgoing(msg=b"5")

        pri.testing_allow_next_outgoing(msg=b"RR5")
        sec.testing_allow_next_incoming(b"RR5")

        pri.testing_allow_next_incoming(b"5")
        _ = pri.read(blocking=True)
        sec.write(addr, b"6")
        sec.testing_allow_next_outgoing(msg=b"6")
        pri.testing_allow_next_incoming(b"6")
        _ = pri.read(blocking=True)

        pri.testing_allow_next_outgoing(msg=b"RR7")
        sec.testing_allow_next_incoming(b"RR7")

        # load up the outgoing queue to avoid sending RR's
        pri.write(addr, msg11)
        pri.write(addr, msg12)
        pri.write(addr, msg14)
        pri.write(addr, msg16)
        pri.write(addr, msg19)
        pri.write(addr, msg20)

        sec.write(addr, b"7")
        sec.write(addr, msg13)
        sec.write(addr, msg15)
        sec.write(addr, msg18)
        sec.write(addr, msg22)

        # the outgoing queues are loaded, control the ordering of the reading
        # and writing of the frames
        sec.testing_allow_next_outgoing(msg=b"7")

        pri.testing_allow_next_outgoing(msg=msg11)
        pri.testing_allow_next_outgoing(msg=msg12)

        sec.testing_allow_next_incoming(msg11)
        in_msg11 = sec.read(blocking=True)
        self.assertEqual(msg11, in_msg11)
        sec.testing_allow_next_outgoing(msg=msg13)

        pri.testing_allow_next_incoming(b"7")
        _ = pri.read(blocking=True)
        pri.testing_allow_next_outgoing(msg=msg14)

        sec.testing_allow_next_outgoing(msg=msg15)

        pri.testing_allow_next_incoming(msg13)
        in_msg13 = pri.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        pri.testing_allow_next_outgoing(msg=msg16)

        sec.testing_allow_next_incoming(msg14)

        sec.testing_allow_next_outgoing(msg=msg17)
        sec.testing_allow_next_outgoing(msg=msg18)

        pri.testing_allow_next_incoming(msg15)
        in_msg15 = pri.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        sec.testing_allow_next_incoming(msg16)

        pri.testing_allow_next_outgoing(msg=msg19)

        pri.write(addr, msg23)
        pri.write(addr, msg25)

        pri.testing_allow_next_incoming(msg18)
        in_msg18 = pri.read(blocking=True)
        self.assertEqual(msg18, in_msg18)
        pri.testing_allow_next_outgoing(msg=msg20)

        sec.write(addr, msg24)
        sec.write(addr, msg27)
        sec.write(addr, msg29)
        sec.write(addr, msg31)

        sec.testing_allow_next_incoming(msg19)
        sec.testing_allow_next_outgoing(msg=msg21)

        sec.testing_allow_next_outgoing(msg=msg22)

        # before sending msg23, make the P-bit expire
        exp = datetime.datetime.now() - datetime.timedelta(
            seconds=pri.network_layer.si.ack_timer_ms/1000.0)
        pri.network_layer._have_pf_bit_time = exp
        pri.testing_allow_next_outgoing(msg=msg23)

        sec.testing_allow_next_incoming(msg20)
        sec.testing_allow_next_outgoing(msg=msg24)

        pri.testing_allow_next_incoming(msg22)
        in_msg22 = pri.read(blocking=True)
        self.assertEqual(msg22, in_msg22)
        pri.testing_allow_next_outgoing(msg=msg25)

        sec.testing_allow_next_incoming(msg23)
        sec.testing_allow_next_outgoing(msg=msg26)

        sec.testing_allow_next_incoming(msg25)
        sec.testing_allow_next_outgoing(msg=msg27)

        pri.testing_allow_next_incoming(msg24)
        in_msg24 = pri.read(blocking=True)
        self.assertEqual(msg24, in_msg24)
        pri.testing_allow_next_incoming(msg26)
        pri.testing_allow_next_outgoing(msg=msg28)
        sec.testing_allow_next_outgoing(msg=msg29)

        pri.write(addr, msg30)

        pri.testing_allow_next_incoming(msg27)
        in_msg27 = pri.read(blocking=True)
        self.assertEqual(msg27, in_msg27)

        sec.testing_allow_next_incoming(msg28)
        in_msg28 = sec.read(blocking=True)
        self.assertEqual(msg12, in_msg28)
        in_msg14 = sec.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        in_msg16 = sec.read(blocking=True)
        self.assertEqual(msg16, in_msg16)
        in_msg19 = sec.read(blocking=True)
        self.assertEqual(msg19, in_msg19)
        in_msg20 = sec.read(blocking=True)
        self.assertEqual(msg20, in_msg20)
        in_msg23 = sec.read(blocking=True)
        self.assertEqual(msg23, in_msg23)
        in_msg25 = sec.read(blocking=True)
        self.assertEqual(msg25, in_msg25)
        sec.testing_allow_next_outgoing(msg=msg31)

        pri.testing_allow_next_incoming(msg29)
        in_msg29 = pri.read(blocking=True)
        self.assertEqual(msg29, in_msg29)

        pri.testing_allow_next_incoming(msg31)
        in_msg31 = pri.read(blocking=True)
        self.assertEqual(msg31, in_msg31)
        pri.testing_allow_next_outgoing(msg=msg30)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        pri.network_layer.test_enabled.clear()
        sec.network_layer.test_enabled.clear()

        in_msg30 = sec.read(blocking=True)
        self.assertEqual(msg30, in_msg30)

        logger.info("waiting for all i frames to be received ...")
        while (sec.network_layer.count_i_frames_received < 9 or
               pri.network_layer.count_i_frames_received < 15):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, pri, sec)

        # clean up and check the result
        logger.debug("."*80)
        logger.info("closing ...")
        sec.close()
        pri.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(11, -1)))
        return

    def test_ex_b_9_1_1_abm_start_up_procedure(self):
        """
        B.9.1.1 ABM start-up procedures

        This test recreates Appendix B example B.9.1.1 ABM start-up
        procedures where address A=1 and B=2

        see ex_b_9_1_1_message.good.log for expected results

        2025-03-22 19:07:37.550612	1 ->	2.SABM	023ff583
        2025-03-22 19:07:37.581364	2 ->	2.UA	02737deb

        :return:
        """
        ln = "ex_b_9_1_1_abm_start_up_procedure.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address2 = cl2.si.address

        # send the request initialization
        res = cl1.setup_data_link(address2, blocking=True)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() == operational_mode.IM or
               cl1.get_data_link_status() == operational_mode.ADM or
               cl2.get_data_link_status() == operational_mode.IM or
               cl2.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        cl2.close()
        cl1.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_1_2_abm_information_exchange(self):
        """
        B.9.1.2 ABM information exchange - Normal ACK by I frame

        This test attempts to recreate the message sequence from Appendix
        B.9.1.2. It includes data link setup by necessity. Unfortunately,
        it is not possible to control the timing of serial port data
        transfers precisely enough on a PC in Python to replicate the
        sequence exactly. Also, a final RR S frame concludes the sequence,
        which is not shown in the example.

        see ex_b_9_1_2_message.good.log for the expected sequence
        """
        ln = "ex_b_9_1_2_abm_information_exchange.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # messages
        msg3 = b"2,I0,0P"
        msg4 = b"1,I0,0P"
        msg5 = b"2,I1,0"
        msg6 = b"2,I1,1F"
        msg8 = b"1,I2,2"
        msg9 = b"2,I2,2P"
        msg10 = b"1,I3,2P"
        msg11 = b"2,I3,3"
        msg12 = b"2,I4,3F"
        msg13 = b"1,I4,4F"

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # B read message 3, send message 6
        cl2.write(address1, msg6)
        cl2.testing_allow_next_incoming(msg3)
        cl2.testing_allow_next_outgoing(msg=msg6)

        # A read in message 4
        cl1.testing_allow_next_incoming(msg4)

        # A read in 1,RR1,F
        cl1.testing_allow_next_outgoing(msg=b"1,RR1,F")

        # B read in message 5 and send message 8
        cl2.write(address1, msg8)
        cl2.testing_allow_next_incoming(msg5)
        cl2.testing_allow_next_outgoing(msg=msg8)

        # B read in message 1,RR1,F
        cl2.testing_allow_next_incoming(b"1,RR1,F")

        # A read in message 6, out message 9
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)

        # B message 10
        cl2.testing_allow_next_outgoing(address1, msg10)

        # A read in message 8
        cl1.write(address2, msg11)
        cl1.testing_allow_next_incoming(msg8)
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B read in message 9
        cl2.write(address1, msg12)
        cl2.testing_allow_next_incoming(msg9)
        cl2.testing_allow_next_outgoing(msg=msg12)

        # A read in message 10
        cl1.write(address2, msg13)
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg13)

        # B read in message 11
        cl2.testing_allow_next_incoming(msg11)

        # A read in message 12
        cl1.testing_allow_next_incoming(msg12)

        # B read in message 13
        cl2.testing_allow_next_incoming(msg13)

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        # wait for the i frames to be received
        logger.info(f"*** waiting for i frames to be received")
        while (cl1.network_layer.count_i_frames_received < 5 or
               cl2.network_layer.count_i_frames_received < 5):
            time.sleep(0.01)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        logger.info(f"*** closing")
        cl2.close()
        cl1.close()

        # self.assertEqual(0, res1)
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_1_3_abm_information_exchange_rr(self):
        """
        B.9.1.3 ABM information exchange - RR as preferred ACK

        This test attempts to recreate the message sequence from Appendix
        B.9.1.3.
        """
        ln = "ex_b_9_1_3_abm_information_exchange_rr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=1,I0,0P"
        msg5 = b"msg5=2,I1,0"
        msg6 = b"msg6=2,RR1,F"
        msg7 = b"msg7=1,I1,1"
        msg8 = b"msg8=1,RR1,F"
        msg9 = b"msg9=2,I2,1P"
        msg10 = b"msg10=2,RR2"
        msg11 = b"msg11=1,I2,2P"

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # B read in message 3
        cl2.testing_allow_next_incoming(msg3)

        # B read in 2,RR1,F
        cl2.testing_allow_next_outgoing(msg=msg6)

        # A read in message 4
        cl1.testing_allow_next_incoming(msg4)

        # A read in message 2,RR1,F
        cl1.testing_allow_next_incoming(msg6)

        # message 7
        cl2.testing_allow_next_outgoing(address1, msg7)

        # A read in 1,RR1,F
        cl1.testing_allow_next_outgoing(msg=msg8)

        # B read in message 5
        cl2.testing_allow_next_incoming(msg5)

        # B read in message 1,RR1,F
        cl2.testing_allow_next_incoming(msg8)

        # A read in message 9
        cl1.testing_allow_next_outgoing(address2, msg9)

        # B read in 2,RR2
        cl2.testing_allow_next_outgoing(msg=msg10)

        # B read in message 11
        cl2.testing_allow_next_outgoing(address1, msg11)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 3 or
               cl2.network_layer.count_i_frames_received < 3):
            time.sleep(0.001)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        cl2.close()
        cl1.close()

        # self.assertEqual(0, res1)
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_1_4_abm_information_exchange_rnr(self):
        """
        B.9.1.4 ABM information exchange - Use of RNR

        This test attempts to recreate the message sequence from Appendix
        B.9.1.4.

        See ex_b_9_1_4_message.good.log for the expected results.

        Note: sometimes this test fails because 2,RR2,P and 2,RNR,
        1 are reversed. This is due to thread task switching on my computer,
        haven't found a way to fix.
        """
        ln = "ex_b_9_1_4_abm_information_exchange_rnr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_4_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=1,I0,0P"
        msg5 = b"msg5=2,I1,0"
        msg6 = b"msg6=2,I1,1F"
        msg7 = b"msg7=1,I2,1F"
        msg8 = b"msg8=2,RNR1"
        msg9 = b"msg9=2,RR2,P"
        msg10 = b"msg10=2,RNR1"
        msg11 = b"msg11=2,I2,1F"
        msg12 = b"msg12=1,RR1,P"
        msg13 = b"msg13=1,I3,1"
        msg15 = b"msg16=2,I4,1"
        msg17 = b"msg17=2,I5,2F"

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        self._setup_links(logger, cl1, address2, cl2)

        # set B's incoming queue size to 1 so it generates RNR messages
        # cl2.network_layer._incoming_queue = queue.Queue(maxsize=1)
        cl2.network_layer.si.window_size_rx = 1

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # B read message 3, send message 6
        cl2.write(address1, msg6)
        cl2.testing_allow_next_incoming(msg3)
        cl2.testing_allow_next_outgoing(msg=msg6)

        # A read message 4, send message 7
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg4)
        cl1.testing_allow_next_outgoing(msg=msg7)

        # B read in message 5
        cl2.testing_allow_next_incoming(msg5)

        # B send 2,RNR1
        cl2.testing_allow_next_outgoing(msg=msg8)

        # A read in message 2,RNR1
        cl1.testing_allow_next_incoming(msg6)

        # B read in message 7
        cl2.testing_allow_next_incoming(msg7)

        cl1.testing_allow_next_incoming(msg8)

        # A send 2,RR2,P
        cl1.testing_allow_next_outgoing(msg=msg9)

        # B read in 2,RNR1
        cl2.testing_allow_next_outgoing(msg=msg10)

        # B read in message 2,RR2,P
        cl2.write(address1, msg11)
        cl2.testing_allow_next_incoming(msg9)

        # A read in message 2,RNR1
        cl1.testing_allow_next_incoming(msg10)

        # message 11
        cl2.testing_allow_next_outgoing(msg=msg11)

        # read from B to make space in the queue
        _ = cl2.read(blocking=True)

        # B send A,RR1,P
        cl2.testing_allow_next_outgoing(msg=msg12)

        # B message 13
        cl2.testing_allow_next_outgoing(address1, msg13)

        # A read in message 11
        cl1.testing_allow_next_incoming(msg11)

        # A read in message 12 and send message 14(5)
        cl1.testing_allow_next_incoming(msg12)
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 15
        cl2.testing_allow_next_outgoing(address1, msg15)

        # A read in message 13 and send message 16(7)
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg13)
        cl1.testing_allow_next_outgoing(msg=msg7)

        # B read in message 14(5) and send message 17
        cl2.write(address1, msg17)
        cl2.testing_allow_next_incoming(msg5)
        cl2.testing_allow_next_outgoing(msg=msg17)
        _ = cl2.read(blocking=True)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        # wait until all messages have been received
        while (cl1.network_layer.count_i_frames_received < 6 or
               cl2.network_layer.count_i_frames_received < 5):
            time.sleep(0.001)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the result
        cl2.close()
        cl1.close()

        # self.assertEqual(0, res1)
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_1_5_abm_information_exchange_ui(self):
        """
        B.9.1.5 ABM information exchange - Use of UI

        This test attempts to recreate the message sequence from Appendix
        B.9.1.5.

        Option 4 adds Unnumbered Information (UI) frames

        See ex_b_9_1_5_message.good.log for the expected results.
        """
        ln = "ex_b_9_1_5_abm_information_exchange_ui.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_5_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=1,I0,0P"
        msg5 = b"msg5=2,UI 1"
        msg6 = b"msg6=2,I1,1F"
        msg7 = b"msg7=1,I1,1F"
        msg8 = b"msg8=1,UI 1"
        msg9 = b"msg9=2,UI 2"
        msg10 = b"msg10=1,I2,2P"
        msg11 = b"msg11=2,I2,2P"
        msg12 = b"msg12=1,UI 2"
        msg13 = b"msg13=1,I3,3F"
        msg14 = b"msg14=2,I3,3F"

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_4_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_4_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        res5 = cl1.send(address2, msg5)
        self.assertEqual(len(msg5), res5)
        cl1.testing_allow_next_outgoing(msg=msg5)

        # B read message 3, send message 6
        cl2.write(address1, msg6)
        cl2.testing_allow_next_incoming(msg3)
        cl2.testing_allow_next_outgoing(msg=msg6)

        # A read message 4, send message 7
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg4)
        cl1.testing_allow_next_outgoing(msg=msg7)

        # B read message 5, send message 8
        res8 = cl2.send(address1, msg8)
        self.assertEqual(len(msg8), res8)
        cl2.testing_allow_next_incoming(msg5)
        cl2.testing_allow_next_outgoing(msg=msg8)

        # A read message 6, send message 9
        res9 = cl1.send(address2, msg9)
        self.assertEqual(len(msg9), res9)
        # message 11 needs to be in the outgoing queue
        res11 = cl1.write(address2, msg11)
        self.assertEqual(len(msg11), res11)
        # read outgoing 9 and incoming 6
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)

        # B read message 7, send message 10
        cl2.write(address1, msg10)
        cl2.testing_allow_next_incoming(msg7)
        cl2.testing_allow_next_outgoing(msg=msg10)

        # A read message 8, send message 11
        cl1.testing_allow_next_incoming(msg8)
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B read message 9, send message 12
        res12 = cl2.send(address1, msg12)
        self.assertEqual(len(msg12), res12)
        # message 14 should be in the outgoing queue
        res14 = cl2.write(address1, msg14)
        self.assertEqual(len(msg14), res14)
        # read outgoing 12 and incoming 9
        cl2.testing_allow_next_incoming(msg9)
        cl2.testing_allow_next_outgoing(msg=msg12)

        # A read message 10, send message 13
        cl1.write(address2, msg13)
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg13)

        # B read message 11, send message 14
        cl2.testing_allow_next_incoming(msg11)
        cl2.testing_allow_next_outgoing(msg=msg14)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        # wait until all messages have been received
        while (cl1.network_layer.count_i_frames_received < 4 or
               cl2.network_layer.count_i_frames_received < 4 or
               cl1.network_layer.count_u_frames_received < 2 or
               cl2.network_layer.count_u_frames_received < 2 or
               cl1.network_layer.count_s_frames_received < 1 or
               cl2.network_layer.count_s_frames_received < 1):
            time.sleep(0.01)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the result
        cl2.close()
        cl1.close()

        # self.assertEqual(0, res1)
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_1_6_abm_resetting_numbering(self):
        """
        B.9.1.6 ABM resetting the numbering

        This test attempts to recreate the message sequence from Appendix
        B.9.1.6. It adds two i frame transmissions on each data link prior to
        resetting the data link

        See ex_b_9_1_6_message.good.log for the expected results.
        """
        ln = "ex_b_9_1_6_abm_resetting_numbering.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_1_6_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"A to B-2"
        msg4 = b"B to A-1"
        msg5 = b"A to B-1"
        msg6 = b"B to A"
        msg7 = b"A to B"
        msg9 = b"2,I0,0P"
        msg10 = b"1,I0,0P"

        th = threading.Thread(target=setup_thread, args=(cl1, address2, logger))
        th.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        r3 = cl1.write(address2, msg3)
        self.assertEqual(len(msg3), r3)

        # message 4
        r4 = cl2.write(address1, msg4)
        self.assertEqual(len(msg4), r4)

        # message 5
        r5 = cl1.write(address2, msg5)
        self.assertEqual(len(msg5), r5)

        # message 6
        r6 = cl2.write(address1, msg6)
        self.assertEqual(len(msg6), r6)

        # message 7
        r7 = cl1.write(address2, msg7)
        self.assertEqual(len(msg7), r7)

        logger.debug("waiting for thread to finish writing ...")
        while (cl1.network_layer.count_i_frames_received < 2 or
               cl2.network_layer.count_i_frames_received < 3):
            time.sleep(0.001)

        # drain incoming messages
        _ = cl1.read(blocking=True)
        _ = cl1.read(blocking=True)
        _ = cl2.read(blocking=True)
        _ = cl2.read(blocking=True)
        _ = cl2.read(blocking=True)

        logger.debug("v"*80)
        # reset the data link
        cl1.setup_data_link(address2)

        logger.debug("waiting for sxxm commands ...")
        # wait for B to begin receiving the message
        while (cl1.network_layer.count_sxxm_commands_written < 2 or
               cl1.network_layer.count_u_frames_received < 2 or
               cl2.network_layer.count_sxxm_commands_received < 2):
            time.sleep(0.001)

        logger.debug("putting nodes into test mode ...")
        # put the nodes into testing mode
        testing_initialize_variables(cl1, cl2)

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg9)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg10)

        cl2.testing_allow_next_incoming()

        cl1.testing_allow_next_incoming()

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        res9 = cl2.read(blocking=True)
        res10 = cl1.read(blocking=True)

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        logger.info("done")
        self.assertEqual(msg9, res9)
        self.assertEqual(msg10, res10)

        sabm = "2,SABM"
        sabm_idx = 0  # gets set to the last sabm message
        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[1:])
                if row[2] == sabm:
                    sabm_idx = len(test_msg_list) - 1
        # remove first rows of data before the numbering is reset
        test_msg_list = test_msg_list[sabm_idx:]

        expected_messages = [
            ["1 ->", "2,SABM", "023ff583"],
            ["2 ->", "2,UA", "02737deb"],
            ["1 ->", "2,I0,0P", "0210322c49302c3050ba0b"],
            ["2 ->", "1,I0,0P", "0110312c49302c3050c462"],
        ]
        for ex in expected_messages:
            self.assertIn(ex, test_msg_list)
        return

    def test_ex_b_9_2_1_abm_start_up_cmd_resp_err(self):
        """
        B.9.2.1 ABM start-up - command and response errors

        This test recreates Appendix B example B.9.2.1 ABM start-up
        command error and response error.

        see ex_b_9_2_1_message.good.log for expected results

        :return:
        """
        ln = "ex_b_9_2_1_abm_start_up_cmd_resp_err.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address2 = cl2.si.address

        # set the error bytes, replace byte 2 with b'\x3e' in the B.SABM message
        cl1.network_layer.dll.serial_port.port.replace_bytes([2], [b'\x3e'])
        # set the error bytes, replace byte 2 with b'\xf3' in the B.UA message
        cl2.network_layer.dll.serial_port.port.replace_bytes([2], [b'\xf3'])

        # send the request initialization
        res = cl1.setup_data_link(address2)
        self.assertEqual(0, res)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() == operational_mode.IM or
               cl1.get_data_link_status() == operational_mode.ADM or
               cl2.get_data_link_status() == operational_mode.IM or
               cl2.get_data_link_status() == operational_mode.ADM):
            time.sleep(0.1)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        self.assertEqual(1,
            cl1.network_layer.dll.error_fcs_verification_failure_count[
                FrameFormat.BASIC])
        self.assertEqual(1,
            cl2.network_layer.dll.error_fcs_verification_failure_count[
                FrameFormat.BASIC])

        # clean up and check the result
        cl2.close()
        cl1.close()

        logger.info("Two FCS failures expected")
        logger.info("done.")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_2_abm_information_exchange_checkpoint_recovery(self):
        """
        B.9.2.2 ABM information exchange - Checkpoint recovery

        This test attempts to recreate the message sequence from Appendix
        B.9.2.2, see ex_b_9_2_2_message.good.log for the expected sequence

        Note! The address of the last "B to A" message differs from the
        example, "2,I5,1", has been changed to "1,I5,1" This is due to
        6.12.4.2.2 Receiving I frames, which states, "If the transmission of
        a P bit or F bit set to 1 is not required, the acknowledgement frames
        may be either commands or responses"
        """
        ln = "ex_b_9_2_2_abm_information_exchange_checkpoint_recovery.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # outgoing messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=1,I0,0P"
        msg5 = b"msg5=2,I1,0"
        msg6 = b"msg6=2,I1,1F"
        msg7 = b"msg7=1,RR1,F"
        msg8 = b"msg8=1,I2,1"
        msg9 = b"msg9=2,I2,2P"
        msg10 = b"msg10=1,I3,1P"
        msg11 = b"msg11=2,I3,3"
        msg12 = b"msg12=2,I4,1F"
        msg13 = b"msg13=1,I4,4F"
        msg14 = b"msg14=1,I5,1"
        # msg15 is msg5 retransmitted

        # set the error bytes, replace byte 2 with b'\x3e' in the B.SABM message
        cl1.network_layer.dll.serial_port.port.replace_bytes([29], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        cl2.write(address1, msg6)
        cl2.testing_allow_next_incoming(msg3)
        cl2.testing_allow_next_outgoing(msg=msg6)

        # read in message 4
        cl1.testing_allow_next_incoming(msg4)

        # read 1,RR1,F
        cl1.testing_allow_next_outgoing(msg=msg7)

        # message 8
        cl2.testing_allow_next_outgoing(address1, msg8)

        # read in message 1,RR1,F
        cl2.testing_allow_next_incoming(msg7)

        # message 9 out, msg 6 in
        # - has to be in the outgoing list when B,I1,1F arrives so it is sent
        # as a response and not a RR
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)

        # message 10
        cl2.testing_allow_next_outgoing(address1, msg10)

        # message 11 out, msg 8 in
        cl1.write(address2, msg11)
        cl1.testing_allow_next_incoming(msg8)
        cl1.testing_allow_next_outgoing(msg=msg11)

        # message 12
        cl2.write(address1, msg12)
        cl2.testing_allow_next_incoming(msg9)
        cl2.testing_allow_next_outgoing(msg=msg12)

        # message 13
        cl1.write(address2, msg13)
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg13)

        # message 14
        cl2.write(address1, msg14)
        cl2.testing_allow_next_incoming(msg11)
        cl2.testing_allow_next_outgoing(msg=msg14)

        # read in message 12
        cl1.testing_allow_next_incoming(msg12)

        cl1.testing_allow_next_outgoing(msg=msg5)

        # read in message 4
        cl1.testing_allow_next_incoming(msg14)

        abort_count = cl1.network_layer.dll.count_aborts

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        # wait for the i and s frames to be received
        while (cl1.network_layer.count_i_frames_received < 5 or
               cl2.network_layer.count_i_frames_received < 5 or
               cl2.network_layer.count_s_frames_received < 1):
            time.sleep(0.001)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)
        self.assertEqual(1, abort_count)

        # clean up and check the result
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_3_abm_information_exchange_checkpoint_recovery_rr(self):
        """
        B.9.2.3 ABM information exchange - Checkpoint recovery, RR ACK

        This test attempts to recreate the message sequence from Appendix
        B.9.2.3.
        """
        ln = "ex_b_9_2_3_abm_information_exchange_checkpoint_recovery_rr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"2,I0,0P"
        msg4 = b"1,I0,0P"
        msg5 = b"2,I1,0"
        msg6 = b"2,RR1,F"
        msg7 = b"1,I1,1"
        msg8 = b"1,RR1,F"
        msg9 = b"2,I2,1P"
        msg10 = b"1,I2,1P"
        msg11 = b"1,RR2"
        msg12 = b"2,I3,2"
        msg13 = b"2,RR1,F"
        msg14 = b"1,I3,1"
        msg15 = b"1,RR3,F"
        msg16 = b"2,I1,3P"
        msg17 = b"2,RR1"
        msg18 = b"2,RR2,F"

        # set the error bytes, replace byte 2 with b'\x3e' in the B.SABM message
        cl1.network_layer.dll.serial_port.port.replace_bytes([21], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # B read message 3
        cl2.testing_allow_next_incoming(msg3)
        in_msg3 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg3)

        # message 6
        cl2.testing_allow_next_outgoing(msg=msg6)

        # message 7
        cl2.testing_allow_next_outgoing(address1, msg7)

        # A read message 4
        cl1.testing_allow_next_incoming(msg4)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # message 8
        cl1.testing_allow_next_outgoing(msg=msg8)

        # A read message 6
        cl1.testing_allow_next_incoming(msg6)

        # message 9
        cl1.testing_allow_next_outgoing(address2, msg9)

        # B read message 8, send message 10
        cl2.write(address1, msg10)
        cl2.testing_allow_next_incoming(msg8)
        cl2.testing_allow_next_outgoing(msg=msg10)

        # A read message 7
        cl1.testing_allow_next_incoming(msg7)
        in_msg7 = cl1.read(blocking=True)
        self.assertEqual(msg7, in_msg7)

        # message 11
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B read message 9
        cl2.testing_allow_next_incoming(msg9)

        # A message 12
        cl1.testing_allow_next_outgoing(address2, msg12)

        # B read message 11
        cl2.testing_allow_next_incoming(msg11)

        # A read message 10
        cl1.testing_allow_next_incoming(msg10)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # B message 13
        cl2.testing_allow_next_outgoing(msg=msg13)

        # B send message 14
        cl2.testing_allow_next_outgoing(address1, msg14)

        # A message 15
        cl1.testing_allow_next_outgoing(msg=msg15)

        # B read message 12
        cl2.testing_allow_next_incoming(msg12)

        # B read message 15
        cl2.testing_allow_next_incoming(msg15)

        # A read message 13
        cl1.testing_allow_next_incoming(msg13)

        # A message 16(5)
        cl1.testing_allow_next_outgoing(msg=msg16)

        # B message 17
        cl2.testing_allow_next_outgoing(msg=msg17)

        # A read message 14
        cl1.testing_allow_next_incoming(msg14)
        in_msg14 = cl1.read(blocking=True)
        self.assertEqual(msg14, in_msg14)

        # A read message 17
        cl1.testing_allow_next_incoming(msg17)

        # B read message 16
        cl2.testing_allow_next_incoming(msg16)

        # B message 18
        cl2.testing_allow_next_outgoing(msg=msg18)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg5 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        in_msg9 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        in_msg12 = cl2.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.debug("waiting for i frames to be received ...")
        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 4 or
               cl2.network_layer.count_i_frames_received < 3):
            time.sleep(0.001)
        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_4_abm_information_exchange_timeout_recovery(self):
        """
        B.9.2.4 ABM information exchange - Time-out recovery, normal ack

        This test attempts to recreate the message sequence from Appendix
        B.9.2.4.
        """
        ln = "ex_b_9_2_4_abm_information_exchange_timeout_recovery.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_4_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"2,I0,0P"
        msg4 = b"1,I0,0P"
        msg5 = b"2,I1,0"
        msg6 = b"1,I1,0"
        msg7 = b"1,RR1,F"
        msg8 = b"1,I2,0"
        msg9 = b"2,I2,2"
        msg10 = b"1,I3,0P"
        msg11 = b"2,I3,3"
        msg12 = b"2,RR3,P"
        msg13 = b"1,I4,0"
        msg14 = b"1,RR4,F"
        msg15 = b"2,I5,0F"

        # set the error bytes, replace byte 2 with b'\x3e' in msg3
        cl1.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # use the retry timeout to delay between sending messages,
        # so there is more delay between the timeouts
        timeout = cl1.network_layer.si.ack_timer_ms / 1000.0

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg6)

        # A read message 4
        cl1.testing_allow_next_incoming(msg4)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # A send message 7
        cl1.testing_allow_next_outgoing(msg=msg7)

        # B send message 8, read message 5
        time.sleep(timeout / 10)
        cl2.write(address1, msg8)
        cl2.testing_allow_next_incoming(msg5)
        cl2.testing_allow_next_outgoing(msg=msg8)

        # B read message 7
        cl2.testing_allow_next_incoming(msg7)

        # A read message 6, send message 9
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)
        in_msg6 = cl1.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # B send message 10
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg10)

        # A send message 11, read message 8
        cl1.write(address2, msg11)
        cl1.testing_allow_next_incoming(msg8)
        cl1.testing_allow_next_outgoing(msg=msg11)
        in_msg8 = cl1.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # A send message 12
        # This causes cl1 to block until the message is generated by the
        # timeout probe process
        cl1.testing_allow_next_outgoing(msg=msg12)

        # B send message 13, read message 9
        cl2.write(address1, msg13)
        cl2.testing_allow_next_incoming(msg9)
        cl2.testing_allow_next_outgoing(msg=msg13)

        # A send message 14, read message 10
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg14)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # B send message 15, read message 12
        # queue up 2,I5,0F so 2 responds to the incoming probe
        # (2,RR3,P) using the next i frame, instead of an s frame
        cl2.write(address1, msg15)
        cl2.testing_allow_next_incoming(msg12)
        if cl2.network_layer.count_i_frames_dropped == 3:
            # this happens if the aborted message is received
            cl2.testing_allow_next_incoming(msg12)

        # B send message 15
        cl2.testing_allow_next_outgoing(msg=msg15)

        # A read message 13
        cl1.testing_allow_next_incoming(msg13)
        in_msg13 = cl1.read(blocking=True)
        self.assertEqual(msg13, in_msg13)

        # A send message "1,RR5"
        cl1.testing_allow_next_outgoing()

        # B read
        cl2.testing_allow_next_incoming(msg14)

        # A read message 15
        cl1.testing_allow_next_incoming(msg15)
        in_msg15 = cl1.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg3 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        in_msg5 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        in_msg9 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg9)
        in_msg11 = cl2.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        logger.info("*** waiting for i frames to be received ...")
        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 6 or
               (cl2.network_layer.count_i_frames_received -
                cl2.network_layer.count_i_frames_dropped) < 3):
            logger.debug(f"cl1.network_layer.count_i_frames_received="
                         f"{cl1.network_layer.count_i_frames_received}")
            logger.debug(f"cl2.network_layer.count_i_frames_received="
                         f"{cl2.network_layer.count_i_frames_received}")
            logger.debug(f"cl2.network_layer.count_i_frames_dropped="
                         f"{cl2.network_layer.count_i_frames_dropped}")
            logger.info("*** waiting ...")
            time.sleep(1.0)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the results
        logger.info("*** closing")
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_5_abm_information_exchange_timeout_recovery_rr(self):
        """
        B.9.2.5 ABM information exchange - Time-out recovery, RR ACK

        This test attempts to recreate the message sequence from Appendix
        B.9.2.5.
        """
        ln = "ex_b_9_2_5_abm_information_exchange_timeout_recovery_rr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_5_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"2,I0,0P"
        msg4 = b"1,I0,0P"
        msg5 = b"2,I1,0"
        msg6 = b"1,I1,0"
        msg7 = b"1,RR1,F"
        msg8 = b"1,I2,0"
        msg9 = b"2,I2,2"
        msg10 = b"1,I3,0P"
        msg11 = b"2,RR3,P"
        msg12 = b"2,RR0,F"
        msg13 = b"1,RR4,F"
        msg14 = b"2,I0,4P"

        # set the error bytes, replace byte 2 with b'\x3e' in the B.SABM message
        cl1.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # use the retry timeout to delay between sending messages,
        # so there is more delay between the timeouts
        timeout = cl1.network_layer.si.ack_timer_ms / 1000.0

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg6)

        # A read message 4
        cl1.testing_allow_next_incoming(msg4)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # A send message 7
        cl1.testing_allow_next_outgoing(msg=msg7)

        # B send message 8, read message 5
        time.sleep(timeout / 10)
        cl2.write(address1, msg8)
        cl2.testing_allow_next_incoming(msg5)
        cl2.testing_allow_next_outgoing(msg=msg8)

        # B read message 7
        cl2.testing_allow_next_incoming(msg7)

        # A send message 9, read message 6
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)
        in_msg6 = cl1.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # cause a timeout here ...
        # A aborts message 9
        logger.debug(f"*** replacing timeout for A to now ...")
        first_to = sorted(cl1.network_layer._write_i_frame_timeouts.keys())[0]
        first_frame = cl1.network_layer._write_i_frame_timeouts[first_to]
        del cl1.network_layer._write_i_frame_timeouts[first_to]
        now = datetime.datetime.now()
        cl1.network_layer._write_i_frame_timeouts[now] = first_frame

        # A read message 8
        cl1.testing_allow_next_incoming(msg8)
        in_msg8 = cl1.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # B send message 10
        time.sleep(timeout / 10)
        cl2.testing_allow_next_outgoing(address1, msg10)

        # A send message 11
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B read message 11
        cl2.testing_allow_next_incoming(msg11)

        # B send message 12
        cl2.testing_allow_next_outgoing(msg=msg12)

        # A read message 10
        cl1.testing_allow_next_incoming(msg10)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # A send message 13
        cl1.testing_allow_next_outgoing(msg=msg13)

        # A read message 12
        cl1.testing_allow_next_incoming(msg12)

        # A send message 14/3
        cl1.testing_allow_next_outgoing(msg=msg14)

        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg3 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        in_msg5 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        in_msg9 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        logger.debug("*** waiting for i frames to be received ...")
        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 4 or
               cl2.network_layer.count_i_frames_received < 4 or
               cl1.network_layer.count_s_frames_received < 1 or
               cl2.network_layer.count_s_frames_received < 3):
            print(f"\ncl1.network_layer.count_i_frames_received="
                  f"{cl1.network_layer.count_i_frames_received}")
            print(f"cl2.network_layer.count_i_frames_received="
                  f"{cl2.network_layer.count_i_frames_received}")
            print(f"cl1.network_layer.count_s_frames_received="
                  f"{cl1.network_layer.count_s_frames_received}")
            print(f"cl2.network_layer.count_s_frames_received="
                  f"{cl2.network_layer.count_s_frames_received}")
            time.sleep(1.0)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the results
        logger.debug("*** closing")
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_6_abm_information_use_of_rej(self):
        """
        B.9.2.6 ABM information exchange - use of REJ

        This test attempts to recreate the message sequence from Appendix
        B.9.2.6.
        """
        ln = "ex_b_9_2_6_abm_information_use_of_rej.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_6_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_2_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=41,I0,0P"
        msg5 = b"msg5=2,I1,0"
        msg6 = b"msg6=1,I1,0"
        msg7 = b"msg7=1,I2,1F"
        msg8 = b"msg8=2,REJ0"
        msg9 = b"msg9=2,I3,2"
        msg10 = b"msg10=1,I2,0"
        msg11 = b"msg11=1,I3,0P"
        msg12 = b"msg12=2,I0,2P"
        msg13 = b"msg13=2,I1,3"
        msg14 = b"msg14=2,I4,1F"
        msg15 = b"msg15=1,I2,4F"

        # set the error bytes, replace byte 2 with b'\x3e' in msg3
        cl1.network_layer.dll.serial_port.port.replace_bytes([16], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        cl2.testing_allow_next_outgoing(address1, msg6)

        # A send message 7, read message 4
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg4)
        cl1.testing_allow_next_outgoing(msg=msg7)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # B read message 5
        cl2.testing_allow_next_incoming(msg5)

        # B send message 8
        cl2.testing_allow_next_outgoing(msg=msg8)

        # A send message 9, read message 6
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)
        in_msg6 = cl1.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # B send message 10
        cl2.testing_allow_next_outgoing(address1, msg10)

        # read msg7 before A processes REJ because the virtual serial port
        # may delete msg7 as part of the Abort process
        cl2.testing_allow_next_incoming(msg7)

        # A read message 8 - 2,REJ0
        cl1.testing_allow_next_incoming(msg8)

        # B send message 11, read message 7
        cl2.write(address1, msg11)
        cl2.testing_allow_next_outgoing(msg=msg11)

        # A send message 12
        cl1.testing_allow_next_outgoing(msg=msg12)

        # A send message 13, read message 10
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg13)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # B send message 14, read message 12
        cl2.write(address1, msg14)
        cl2.testing_allow_next_incoming(msg12)
        if cl2.network_layer.count_i_frames_dropped == 3:
            # msg9 was received and dropped, not aborted
            cl2.testing_allow_next_incoming(msg12)
        cl2.testing_allow_next_outgoing(msg=msg14)
        in_msg12 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg12)

        # A send message 15, read message 11
        cl1.write(address2, msg15)
        cl1.testing_allow_next_incoming(msg11)
        cl1.testing_allow_next_outgoing(msg=msg15)
        in_msg11 = cl1.read(blocking=True)
        self.assertEqual(msg11, in_msg11)

        # B read message 13
        cl2.testing_allow_next_incoming(msg13)

        # A read message 14
        cl1.testing_allow_next_incoming(msg14)

        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg13 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg13)
        logger.debug(f"*** cl2.read in_msg13={in_msg13}")
        in_msg14 = cl1.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        logger.debug(f"*** cl1.read in_msg14={in_msg14}")
        in_msg15 = cl2.read(blocking=True)
        self.assertEqual(msg7, in_msg15)
        logger.debug(f"*** cl2.read in_msg15={in_msg15}")
        in_msg16 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg16)
        logger.debug(f"*** cl2.read in_msg16={in_msg16}")

        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 5 or
               (cl2.network_layer.count_i_frames_received -
                cl2.network_layer.count_i_frames_dropped) < 3 or
               cl1.network_layer.count_s_frames_received < 1):
            logger.info("*** waiting for i frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_i_frames_received="
                         f"{cl1.network_layer.count_i_frames_received}")
            logger.debug(f"  cl2.network_layer.count_i_frames_received="
                         f"{cl2.network_layer.count_i_frames_received}")
            logger.debug(f"  cl2.network_layer.count_i_frames_dropped="
                         f"{cl2.network_layer.count_i_frames_dropped}")
            logger.debug(f"  cl1.network_layer.count_s_frames_received="
                         f"{cl1.network_layer.count_s_frames_received}")
            logger.debug(f"  cl2.network_layer.count_s_frames_received="
                         f"{cl2.network_layer.count_s_frames_received}")
            time.sleep(1.0)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the results
        logger.debug("*** closing")
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_7_abm_information_use_of_rej_no_checkpoint(self):
        """
        B.9.2.7 ABM information exchange - use of REJ

        This test attempts to recreate the message sequence from Appendix
        B.9.2.7.
        """
        ln = "ex_b_9_2_7_abm_information_use_of_rej_no_checkpoint.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_7_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_2_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_2_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"2,I2,4"
        msg4 = b"2,I4,1F"
        msg5 = b"2,I3,4"
        msg6 = b"1,I5,2P"
        msg7 = b"2,I4,5P"
        msg8 = b"2,REJ2"
        msg9 = b"2,I5,5"
        msg10 = b"2,I6,2F"
        msg11 = b"1,I2,6F"
        msg12 = b"1,I7,2"
        msg13 = b"2,I3,7P"
        msg14 = b"2,I4,7"
        msg15 = b"1,I0,3P"

        # set the error bytes, replace byte 2 with b'\x3e' in msg3
        cl1.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug(f"*** configuring starting sequence numbers")
        cl1.network_layer.v_s = 1
        cl1.network_layer.v_r = 4
        cl1.network_layer._last_received_n_r = 1
        cl1.network_layer._have_pf_bit = False
        cl1.network_layer._have_remote_pf_bit = False

        cl2.network_layer.v_s = 3
        cl2.network_layer.v_r = 1
        cl2.network_layer._last_received_n_r = 4
        cl2.network_layer._have_pf_bit = False
        cl2.network_layer._have_remote_pf_bit = True

        logger.debug("cl1 at start: ")
        logger.debug(f"  cl1.network_layer.v_s="
                     f"{cl1.network_layer.v_s}")
        logger.debug(f"  cl1.network_layer.v_r="
                     f"{cl1.network_layer.v_r}")
        logger.debug(f"  cl1.network_layer._last_received_n_r="
                     f"{cl1.network_layer._last_received_n_r}")
        logger.debug(f"  cl1.network_layer._checkpoint_n_r="
                     f"{cl1.network_layer._checkpoint_n_r}")
        logger.debug("cl2 at start: ")
        logger.debug(f"  cl2.network_layer.v_s="
                     f"{cl2.network_layer.v_s}")
        logger.debug(f"  cl2.network_layer.v_r="
                     f"{cl2.network_layer.v_r}")
        logger.debug(f"  cl2.network_layer._last_received_n_r="
                     f"{cl2.network_layer._last_received_n_r}")
        logger.debug(f"  cl2.network_layer._checkpoint_n_r="
                     f"{cl2.network_layer._checkpoint_n_r}")

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # A send message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # B send message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # A send message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        logger.debug(f"*** returning Poll bit to cl2")
        cl2.network_layer._have_pf_bit = True
        logger.debug(f"*** advancing N(R) on cl2")
        # not shown in B.9.2.7 is B accepting a message from A with N(S)=1
        cl2.network_layer.v_r = 2

        # B send message 6
        cl2.testing_allow_next_outgoing(address1, msg6)

        # A send message 7, read message 4
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg4)
        cl1.testing_allow_next_outgoing(msg=msg7)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # B read message 5
        cl2.testing_allow_next_incoming(msg5)

        # B send message 8 - 2,REJ2
        cl2.testing_allow_next_outgoing(msg=msg6)

        # A send message 9
        cl1.testing_allow_next_outgoing(address2, msg9)

        # A read message 6
        cl1.testing_allow_next_incoming(msg6)
        in_msg6 = cl1.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # B read message 7
        cl2.testing_allow_next_incoming(msg7)

        # A read message 8
        cl1.testing_allow_next_incoming(msg8)

        # B send message 10 - 2,I6,2F
        cl2.testing_allow_next_outgoing(address1, msg10)

        # A send message 11 - retransmission of 3
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B send message 12 - 1,I7,2
        cl2.testing_allow_next_outgoing(address1, msg12)

        # A send message 13 - retransmission of 5, read 10
        cl1.testing_allow_next_incoming(msg10)
        cl1.testing_allow_next_outgoing(msg=msg13)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # A send message 14 - retransmission of 7
        cl1.testing_allow_next_outgoing(msg=msg14)

        # B send message 15, read 11(3)
        cl2.write(address1, msg15)
        cl2.testing_allow_next_incoming(msg11)
        cl2.testing_allow_next_outgoing(msg=msg15)
        logger.debug(f"*** cl2.read in_msg11(msg3)={msg3}")
        in_msg11 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg11)

        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        logger.debug(f"*** cl1.read in_msg12={msg12}")
        in_msg12 = cl1.read(blocking=True)
        self.assertEqual(msg12, in_msg12)

        logger.debug(f"*** cl2.read in_msg13(msg5)={msg5}")
        in_msg13 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg13)

        logger.debug(f"*** cl2.read in_msg14(msg7)={msg7}")
        in_msg14 = cl2.read(blocking=True)
        self.assertEqual(msg7, in_msg14)

        logger.debug(f"*** cl1.read in_msg15={msg15}")
        in_msg15 = cl1.read(blocking=True)
        self.assertEqual(msg15, in_msg15)

        logger.debug(f"*** cl2.read in_msg16(msg9)={msg9}")
        in_msg16 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg16)

        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 5 or
               cl2.network_layer.count_i_frames_received < 6 or
               cl1.network_layer.count_s_frames_received < 1):
            logger.info("*** waiting for i frames to be received ...")
            logger.debug(f"cl1.network_layer.count_i_frames_received="
                         f"{cl1.network_layer.count_i_frames_received}")
            logger.debug(f"cl2.network_layer.count_i_frames_received="
                         f"{cl2.network_layer.count_i_frames_received}")
            logger.debug(f"cl1.network_layer.count_s_frames_received="
                         f"{cl1.network_layer.count_s_frames_received}")
            logger.debug(f"cl2.network_layer.count_s_frames_received="
                         f"{cl2.network_layer.count_s_frames_received}")
            time.sleep(0.5)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the results
        logger.debug("*** closing")
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_2_8_abm_information_use_of_srej(self):
        """
        B.9.2.8 ABM information exchange - use of SREJ

        This test attempts to recreate the message sequence from Appendix
        B.9.2.8.

        Note: This example does not abort message "B,I3,2" because there is
        no reason to abort messages when using SREJ. This changes the ending
        sequence to:

        A to B ... B,I0,2P | B,I4,3 | -
        B to A ... A,SREJ0,P | A,I3,0 | B,I4,4F

        """
        ln = "ex_b_9_2_8_abm_information_use_of_srej.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_2_8_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_31_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_31_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # messages
        msg3 = b"msg3=2,I0,0P"
        msg4 = b"msg4=1,I0,0P"
        msg5 = b"msg5=2,I1,0"
        msg6 = b"msg6=1,I1,0"
        msg7 = b"msg7=1,I2,1F"
        msg8 = b"msg8=2,SREJ0"
        msg9 = b"msg9=2,I3,2"
        msg10 = b"msg10=1,I2,0"
        msg11 = b"msg11=2,I0,2P"
        msg12 = b"msg12=1,SREJ0,P"
        msg13 = b"msg13=1,I3,0"
        msg14 = b"msg14=2,I4,3"
        msg15 = b"msg15=2,I4,3F"
        msg16 = b"msg16=1,I5,4F"

        cl1.network_layer.si.window_size_tx = 16
        cl1.network_layer.si.window_size_rx = 16

        # set the error bytes, replace byte 2 with b'\x3e' in msg3
        cl1.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("start sending ...")

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl2.testing_allow_next_outgoing(address1, msg4)

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        cl2.testing_allow_next_outgoing(address1, msg6)

        # A send message 7, read message 4
        cl1.write(address2, msg7)
        cl1.testing_allow_next_incoming(msg4)
        cl1.testing_allow_next_outgoing(msg=msg7)
        in_msg4 = cl1.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # B read message 5
        cl2.testing_allow_next_incoming(msg5)

        # B send message 8
        cl2.testing_allow_next_outgoing(msg=msg8)

        # A send message 9, read message 6
        cl1.write(address2, msg9)
        cl1.testing_allow_next_incoming(msg6)
        cl1.testing_allow_next_outgoing(msg=msg9)
        in_msg6 = cl1.read(blocking=True)
        self.assertEqual(msg6, in_msg6)

        # B send message 10
        cl2.testing_allow_next_outgoing(address1, msg10)

        # B read message 7
        cl2.testing_allow_next_incoming(msg7)

        # A read message 8 - 2,REJ0
        cl1.testing_allow_next_incoming(msg8)

        # A send message 11 - retransmitted 3
        cl1.testing_allow_next_outgoing(msg=msg11)

        # B send message 12
        cl2.testing_allow_next_outgoing(msg=msg12)

        cl1.write(address2, msg14)

        # A read message 10
        cl1.testing_allow_next_incoming(msg10)
        in_msg10 = cl1.read(blocking=True)
        self.assertEqual(msg10, in_msg10)

        # B send message 13
        cl2.testing_allow_next_incoming(msg9)
        cl2.testing_allow_next_outgoing(address1, msg13)

        # A send message 14
        cl1.testing_allow_next_outgoing(msg=msg14)

        # A read message 12
        cl1.testing_allow_next_incoming(msg12)

        # B put message 15 into incoming queue
        cl2.write(address2, msg15)
        # B read message 11
        cl2.testing_allow_next_incoming(msg11)
        in_msg11 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg11)
        in_msg5 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        in_msg7 = cl2.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        in_msg9 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        # B send message 15
        cl2.testing_allow_next_outgoing(msg=msg15)

        # A read message 13
        cl1.write(address2, msg16)
        cl1.testing_allow_next_incoming(msg13)
        in_msg13 = cl1.read(blocking=True)
        self.assertEqual(msg13, in_msg13)
        cl1.testing_allow_next_outgoing(msg=msg16)

        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg14 = cl2.read(blocking=True)
        self.assertEqual(msg14, in_msg14)
        in_msg15 = cl1.read(blocking=True)
        self.assertEqual(msg15, in_msg15)
        in_msg16 = cl2.read(blocking=True)
        self.assertEqual(msg16, in_msg16)

        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < 5 or
               cl2.network_layer.count_i_frames_received < 6 or
               cl1.network_layer.count_s_frames_received < 2 or
               cl2.network_layer.count_s_frames_received < 1):
            logger.info("*** waiting for i frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_i_frames_received="
                         f"{cl1.network_layer.count_i_frames_received}")
            logger.debug(f"  cl2.network_layer.count_i_frames_received="
                         f"{cl2.network_layer.count_i_frames_received}")
            logger.debug(f"  cl1.network_layer.count_s_frames_received="
                         f"{cl1.network_layer.count_s_frames_received}")
            logger.debug(f"  cl2.network_layer.count_s_frames_received="
                         f"{cl2.network_layer.count_s_frames_received}")
            time.sleep(1.0)

        self._wait_for_all_messages(logger, cl1, cl2)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the results
        logger.debug("*** closing")
        cl2.close()
        cl1.close()

        logger.info("One FCS failure expected")
        logger.info("done")

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_9_3_1_abm_contention_sabm(self):
        """
        B.9.3.1 ABM contention - SABM and SABM

        This test attempts to recreate the message sequence from Appendix
        B.9.3.1.
        """
        ln = "ex_b_9_3_1_abm_contention_sabm.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th2 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th1.start()
        th2.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        logger.debug(f"out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        expected_messages = ["2,SABM", "1,SABM", "2,UA", "1,UA"]
        for ex in expected_messages:
            self.assertIn(ex, test_msg_list)
        return

    def test_ex_b_9_3_2_abm_contention_sabm_with_tx_errors(self):
        """
        B.9.3.2 ABM contention - SABM and SABM with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.2.
        """
        ln = "ex_b_9_3_2_abm_contention_sabm_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # set the error bytes, replace byte 2 with b'\x3e' in msg3
        cl2.network_layer.dll.serial_port.port.replace_bytes([3], [b'\x00'])

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th2 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th1.start()
        th2.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        logger.debug(f"out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        logger.info("One FCS failure expected")
        logger.info("done")

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        self.assertEqual(2, test_msg_list.count("1,SABM"))
        self.assertEqual(1, test_msg_list.count("1,UA"))
        self.assertEqual(1, test_msg_list.count("2,SABM"))
        self.assertEqual(1, test_msg_list.count("2,UA"))
        return

    def test_ex_b_9_3_3_abm_contention_disc(self):
        """
        B.9.3.3 ABM contention - DISC and DISC

        This test attempts to recreate the message sequence from Appendix
        B.9.3.3.
        """
        ln = "ex_b_9_3_3_abm_contention_disc.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        th2 = threading.Thread(target=disconnect_thread,
                               args=(cl1, address2, logger))
        th2.start()
        th3 = threading.Thread(target=disconnect_thread,
                               args=(cl2, address1, logger))
        th3.start()

        while (cl1.network_layer.count_u_frames_received < 3 or
               cl2.network_layer.count_u_frames_received < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl2.network_layer.count_u_frames_received="
                         f"{cl2.network_layer.count_u_frames_received}")
            time.sleep(1.0)

        logger.info("done")

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["2,SABM", "2,UA"]
        self.assertListEqual(setup_list, test_msg_list[:2])

        disc_list = ["1,DISC", "2,DISC"]
        self.assertListEqual(disc_list, sorted(test_msg_list[2:4]))

        res_list = ["1,UA", "2,UA"]
        self.assertListEqual(res_list, sorted(test_msg_list[4:]))
        return

    def test_ex_b_9_3_4_abm_contention_disc_with_tx_errors(self):
        """
        B.9.3.4 ABM contention - DISC and DISC with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.4.
        """
        ln = "ex_b_9_3_4_abm_contention_disc_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_4_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # set the error bytes
        cl2.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        th2 = threading.Thread(target=disconnect_thread,
                               args=(cl1, address2, logger))
        th2.start()
        th3 = threading.Thread(target=disconnect_thread,
                               args=(cl2, address1, logger))
        th3.start()

        while (cl1.network_layer.count_u_frames_received < 3 or
               cl2.network_layer.count_u_frames_received < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl2.network_layer.count_u_frames_received="
                         f"{cl2.network_layer.count_u_frames_received}")
            time.sleep(1.0)

        logger.info("done")

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["2,SABM", "2,UA"]
        self.assertListEqual(setup_list, test_msg_list[:2])

        disc_list = ["1,DISC", "2,DISC"]
        self.assertListEqual(disc_list, sorted(test_msg_list[2:4]))

        self.assertEqual("2,UA", test_msg_list[4])

        res_list = ["1,DISC", "1,DM"]
        self.assertListEqual(res_list, test_msg_list[5:])
        return

    def test_ex_b_9_3_5_abm_contention_disc_and_sabm(self):
        """
        B.9.3.5 ABM contention - DISC and SABM

        This test attempts to recreate the message sequence from Appendix
        B.9.3.5.
        """
        ln = "ex_b_9_3_5_abm_contention_disc_and_sabm.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_5_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        th2 = threading.Thread(target=disconnect_thread,
                               args=(cl1, address2, logger))
        th2.start()
        th3 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th3.start()

        while (cl1.network_layer.count_u_frames_received < 3 or
               cl2.network_layer.count_u_frames_received < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl2.network_layer.count_u_frames_received="
                         f"{cl2.network_layer.count_u_frames_received}")
            time.sleep(1.0)

        logger.info("done")

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["2,SABM", "2,UA"]
        self.assertListEqual(setup_list, test_msg_list[:2])

        disc_list = ["1,SABM", "2,DISC"]
        self.assertListEqual(disc_list, sorted(test_msg_list[2:4]))

        res_list = ["1,DM", "2,DM"]
        self.assertListEqual(res_list, sorted(test_msg_list[4:]))
        return

    def test_ex_b_9_3_6_a_abm_contention_disc_and_sabm_with_tx_errors(self):
        """
        B.9.3.6.a ABM contention - DISC and SABM with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.6. part A
        """
        ln = "ex_b_9_3_6_a_abm_contention_disc_and_sabm_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_6_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        # set the error bytes
        cl2.network_layer.dll.serial_port.port.replace_bytes([10, 16],
                                                             [b'\x00', b'\x00'])

        logger.debug("=" * 80)
        logger.debug("link available")

        th2 = threading.Thread(target=disconnect_thread,
                               args=(cl1, address2, logger))
        th2.start()
        th3 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th3.start()

        while (cl1.network_layer.count_u_frames_received < 2 or
               cl2.network_layer.count_u_frames_received < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl2.network_layer.count_u_frames_received="
                         f"{cl2.network_layer.count_u_frames_received}")
            time.sleep(1.0)

        logger.info("done")

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["2,SABM", "2,UA"]
        self.assertListEqual(setup_list, test_msg_list[:2])

        disc_list = ["1,SABM", "2,DISC"]
        self.assertListEqual(disc_list, sorted(test_msg_list[2:4]))

        res_list = ["2,DM", "2,DISC", "2,DM"]
        self.assertListEqual(res_list, test_msg_list[4:])
        return

    def test_ex_b_9_3_6_b_abm_contention_disc_and_sabm_with_tx_errors(self):
        """
        B.9.3.6.b ABM contention - DISC and SABM with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.6. part B

        Note: I believe the part B diagram should show A's first two
        messages being dropped, "B,DISC" and "A,DM".
        - if B received "B,DISC" it wouldn't time-out and resend A,SABM
        - if B received "A,DM" it wouldn't time-out and resend A,SABM
        """
        ln = "ex_b_9_3_6_b_abm_contention_disc_and_sabm_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_6_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([10, 16],
                                                             [b'\x00', b'\x00'])

        logger.debug("=" * 80)
        logger.debug("link available")

        th2 = threading.Thread(target=disconnect_thread,
                               args=(cl1, address2, logger))
        th2.start()
        th3 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th3.start()

        while (cl1.network_layer.count_u_frames_received < 2 or
               cl1.network_layer.count_u_frames_written < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl1.network_layer.count_u_frames_written="
                         f"{cl1.network_layer.count_u_frames_written}")
            time.sleep(1.0)

        logger.debug("T"*80)
        # need to control the timing of the time-out transmissions....
        # put the nodes into testing mode
        testing_initialize_variables(cl1, cl2)

        logger.info("ready... ")

        cl1.testing_allow_next_outgoing(0, b"2,DISC")
        cl2.testing_allow_next_outgoing(0, b"1,SABM")

        cl1.testing_allow_next_incoming(b"1,SABM")
        cl2.testing_allow_next_incoming(b"2,DISC")

        cl1.testing_allow_next_outgoing(0, b"1,DM")
        cl2.testing_allow_next_outgoing(0, b"2,DM")

        # take the nodes out of testing mode
        logger.info(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        while (cl1.network_layer.count_u_frames_received < 4 or
               cl2.network_layer.count_u_frames_received < 3):
            logger.info("waiting for u frames to be received ...")
            logger.debug(f"  cl1.network_layer.count_u_frames_received="
                         f"{cl1.network_layer.count_u_frames_received}")
            logger.debug(f"  cl2.network_layer.count_u_frames_received="
                         f"{cl2.network_layer.count_u_frames_received}")
            time.sleep(0.1)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.info("done")
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["2,SABM", "2,UA"]
        self.assertListEqual(setup_list, test_msg_list[:2])

        disc_list = ["1,SABM", "2,DISC"]
        self.assertListEqual(disc_list, sorted(test_msg_list[2:4]))

        self.assertEqual("1,DM", test_msg_list[4])

        res_list = ["2,DISC", "1,SABM", "1,DM", "2,DM"]
        self.assertListEqual(res_list, test_msg_list[5:])
        return

    def test_ex_b_9_3_7_abm_contention_sabme_and_sabm(self):
        """
        B.9.3.7 ABM contention - SABME and SABM

        This test attempts to recreate the message sequence from Appendix
        B.9.3.7.

        Note: change from example, the retransmission of "B,SABME" must be based
        upon receipt of "B,DM". Otherwise it is possible for A to receive
        "B,DM" after sending the retransmission which would cause the link
        setup to fail.
        """
        ln = "ex_b_9_3_7_abm_contention_sabme_and_sabm.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_7_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        logger.debug("=" * 80)

        # set A to prefer SABME over SABM and B the opposite
        cl1.network_layer.prefer_extended_sequence_numbers = True
        cl2.network_layer.prefer_extended_sequence_numbers = False

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th2 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th1.start()
        th2.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        logger.debug(f"out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["1,SABM", "2,SABME"]
        self.assertListEqual(setup_list, sorted(test_msg_list[:2]))

        res_list = ["1,DM", "2,DM"]
        self.assertListEqual(res_list, sorted(test_msg_list[2:4]))

        disc_list = ["2,SABME", "2,UA"]
        self.assertListEqual(disc_list, test_msg_list[4:])
        return

    def test_ex_b_9_3_8_a_abm_contention_sabme_and_sabm_with_tx_errors(self):
        """
        B.9.3.8.a ABM contention - SABME and SABM with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.8.a

        Note: change from example, timeout is required before A re-sends "B,
        SABME" because the retransmission must be based upon receipt of "B,
        DM", which is not received in this example. See Example B.9.3.7
        """
        ln = "ex_b_9_3_8_a_abm_contention_sabme_and_sabm_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_8_a_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([2], [b'\x00'])

        logger.debug("=" * 80)

        # set A to prefer SABME over SABM and B the opposite
        cl1.network_layer.prefer_extended_sequence_numbers = True
        cl2.network_layer.prefer_extended_sequence_numbers = False

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th2 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th1.start()
        th2.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        logger.debug(f"out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["1,SABM", "2,SABME"]
        self.assertListEqual(setup_list, sorted(test_msg_list[:2]))

        self.assertEqual("1,DM", test_msg_list[2])

        disc_list = ["2,SABME", "2,UA"]
        self.assertListEqual(disc_list, test_msg_list[3:])
        return

    def test_ex_b_9_3_8_b_abm_contention_sabme_and_sabm_with_tx_errors(self):
        """
        B.9.3.8.b ABM contention - SABME and SABM with transmission errors

        This test attempts to recreate the message sequence from Appendix
        B.9.3.8.b
        """
        ln = "ex_b_9_3_8_b_abm_contention_sabme_and_sabm_with_tx_errors.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_9_3_8_b_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # set the error bytes
        cl2.network_layer.dll.serial_port.port.replace_bytes([2], [b'\x00'])

        logger.debug("=" * 80)

        # set A to prefer SABME over SABM and B the opposite
        cl1.network_layer.prefer_extended_sequence_numbers = True
        cl2.network_layer.prefer_extended_sequence_numbers = False

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th2 = threading.Thread(target=setup_thread,
                               args=(cl2, address1, logger))
        th1.start()
        th2.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        logger.debug(f"out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        test_msg_list = []
        with open(record_filename) as fd:
            fdreader = csv.reader(fd, delimiter="\t")
            for row in fdreader:
                if not row:  # blank lines
                    continue
                test_msg_list.append(row[2])

        setup_list = ["1,SABM", "2,SABME"]
        self.assertListEqual(setup_list, sorted(test_msg_list[:2]))

        self.assertEqual("2,DM", test_msg_list[2])

        disc_list = ["1,SABM", "1,UA"]
        self.assertListEqual(disc_list, test_msg_list[3:])
        return

    def test_ex_b_10_1_srej_with_f_bit_zero(self):
        """
        B.10.1 I frame recovery due to SREJ frame with F bit set to zero

        This test attempts to recreate the message sequence from Appendix
        B.10.1.
        """
        ln = "ex_b_10_1_srej_with_f_bit_zero.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_10_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address2 = cl2.si.address

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([10, 20],
                                                             [b'\x00', b'\x00'])

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        cl1.write(address2, b'dead')
        cl1.write(address2, b'beef')
        cl1.write(address2, b'hello')
        cl1.write(address2, b'world')

        while (cl1.network_layer.count_s_frames_received < 2 or
               cl2.network_layer.count_i_frames_received < 4):
            time.sleep(0.1)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(0, 5)))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(5, 7), strict=False))
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   rows=(7, -1)))
        return

    def test_ex_b_10_2_srej_with_f_bit_zero_is_lost(self):
        """
        B.10.2 I frame recovery due to SREJ frame with F bit set to zero is lost

        This test attempts to recreate the message sequence from Appendix
        B.10.2.
        """
        ln = "ex_b_10_2_srej_with_f_bit_zero_is_lost.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_10_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address2 = cl2.si.address

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([10, 20],
                                                             [b'\x00', b'\x00'])
        cl2.network_layer.dll.serial_port.port.replace_bytes([10], [b'\x00'])

        logger.debug("=" * 80)

        th1 = threading.Thread(target=setup_thread,
                               args=(cl1, address2, logger))
        th1.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("=" * 80)
        logger.debug("link available")

        cl1.write(address2, b'dead')
        cl1.write(address2, b'beef')
        cl1.write(address2, b'hello')
        cl1.write(address2, b'world')

        while (cl1.network_layer.count_s_frames_received < 2 or
               cl2.network_layer.count_i_frames_received < 4):
            time.sleep(0.1)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_b_10_3_srej_retransmitted_i_frames_are_lost(self):
        """
        B.10.3 I frame recovery when retransmitted i frames are lost

        This test attempts to recreate the message sequence from Appendix
        B.10.3.
        """
        ln = "ex_b_10_3_srej_retransmitted_i_frames_are_lost.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_b_10_3_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_32_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address2 = cl2.si.address

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([10, 32, 43, 76],
                                                             [b'\x00'] * 4)

        self._setup_links(logger, cl1, address2, cl2)

        logger.debug("=" * 80)
        logger.debug("link available")

        msg3 = b"drop1"
        msg4 = b"hello"
        msg5 = b"drop2"
        msg6 = b"drop3"
        msg7 = b"world"
        msg8 = b"dead"
        msg9 = b"beef"

        # message 3
        cl1.testing_allow_next_outgoing(address2, msg3)

        # message 4
        cl1.testing_allow_next_outgoing(address2, msg4)

        # B read in message 4
        cl2.testing_allow_next_incoming(msg4)

        # B send SREJ-1
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=0, N(R)=0, Info=<>")

        # message 5
        cl1.testing_allow_next_outgoing(address2, msg5)

        # message 6
        cl1.testing_allow_next_outgoing(address2, msg6)

        # message 7
        cl1.testing_allow_next_outgoing(address2, msg7)
        cl1.flush()

        # B read in message 7
        # B must read before A reads the SREJ so B's DLL doesn't delete msg7
        # in response to receiving the abort sequence
        cl2.testing_allow_next_incoming(msg7)

        # A read in message SREJ
        cl1.testing_allow_next_incoming(b"SREJ, F=0, N(R)=0, Info=<>")

        # B send SREJ-2
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=0, N(R)=2, Info=<3>")

        # re-send message 3
        cl1.testing_allow_next_outgoing(msg=msg3)

        # B read in message 3
        cl2.testing_allow_next_incoming(msg3)

        # A read in message SREJ-2
        cl1.testing_allow_next_incoming(b"SREJ, F=0, N(R)=2, Info=<3>")

        # B send SREJ-3
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=1, N(R)=2, Info=<3>")
        in_msg3 = cl2.read(blocking=True)
        self.assertEqual(msg3, in_msg3)
        in_msg4 = cl2.read(blocking=True)
        self.assertEqual(msg4, in_msg4)

        # re-send message 5
        cl1.testing_allow_next_outgoing(msg=msg5)

        # re-send message 6
        cl1.testing_allow_next_outgoing(msg=msg6)

        # A read in message SREJ-3
        cl1.testing_allow_next_incoming(b"SREJ, F=1, N(R)=2, Info=<3>")

        # B read in message 6
        cl2.testing_allow_next_incoming(msg6)

        # B send SREJ-4
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=0, N(R)=2, Info=<>")

        # message 8
        cl1.testing_allow_next_outgoing(address2, msg8)

        # B read in message 8
        cl2.testing_allow_next_incoming(msg8)

        # A read in message SREJ-4
        cl1.testing_allow_next_incoming(b"SREJ, F=0, N(R)=2, Info=<>")

        # re-send message 5
        cl1.testing_allow_next_outgoing(msg=msg5)

        # B read in message 5
        cl2.testing_allow_next_incoming(msg5)

        # message 9
        cl1.testing_allow_next_outgoing(address2, msg9)

        # B send RR
        cl2.testing_allow_next_outgoing(msg=b"RR, F=1, N(R)=6")
        in_msg5 = cl2.read(blocking=True)
        self.assertEqual(msg5, in_msg5)
        in_msg6 = cl2.read(blocking=True)
        self.assertEqual(msg6, in_msg6)
        in_msg7 = cl2.read(blocking=True)
        self.assertEqual(msg7, in_msg7)
        in_msg8 = cl2.read(blocking=True)
        self.assertEqual(msg8, in_msg8)

        # A read in message RR
        cl1.testing_allow_next_incoming(b"RR, F=1, N(R)=6")

        # B read in message 9
        cl2.testing_allow_next_incoming(msg9)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg9 = cl2.read(blocking=True)
        self.assertEqual(msg9, in_msg9)

        while (cl1.network_layer.count_s_frames_received < 6 or
               cl2.network_layer.count_i_frames_received < 7):
            time.sleep(0.1)
        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_ex_e_1_fcs_negotiation(self):
        """
        Annex E
        E.1 16/32-bit FCS negotiation - General case
        """
        ln = "ex_e_1_fcs_negotiation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_e_1_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_1_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_1_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        th1 = threading.Thread(target=xid_thread, args=(cl1, AddressField.ALL_STATION_INT,
                                                        logger))
        th2 = threading.Thread(target=xid_thread, args=(cl2, AddressField.ALL_STATION_INT,
                                                        logger))
        th1.start()
        th2.start()

        while (cl1.expecting_xid_response or
               not cl2.negotiated_identification or
               cl2.expecting_xid_response or
               not cl1.negotiated_identification):
            time.sleep(0.01)

        logger.debug("=" * 80)
        res1 = cl1.setup_data_link(cl1.remote_address)
        self.assertEqual(0, res1)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th1.join()
        th2.join()

        logger.debug("link available")

        logger.debug("^"*80)
        msg = b"Hello World!"
        res2 = cl1.write(cl1.remote_address, msg)
        self.assertEqual(12, res2)
        res3 = cl2.read(blocking=True)
        self.assertEqual(msg, res3)

        cl1_link_14 = cl1.network_layer.si.enabled_option_14
        cl2_link_14 = cl2.network_layer.si.enabled_option_14

        # wait for 2 to send RR
        while cl1.network_layer.count_s_frames_received < 1:
            time.sleep(0.01)

        logger.debug("v"*80)
        res4 = cl2.disconnect_data_link(cl2.remote_address)
        self.assertEqual(0, res4)

        # wait for both stations to leave ABM
        while (cl1.get_data_link_status() != operational_mode.ADM or
               cl2.get_data_link_status() != operational_mode.ADM):
            time.sleep(0.1)

        # send a Test message to verify the FCS has switched back to 16-bit
        logger.debug("t"*80)
        res5 = cl1.test(cl1.remote_address, blocking=True)
        self.assertEqual(cl1.SUCCESS, res5[0])

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(True, cl1.network_layer.si.enabled_option_14)
        self.assertEqual(True, cl1.network_layer.si.enabled_option_14_1)
        self.assertEqual(True, cl2.network_layer.si.enabled_option_14)
        self.assertEqual(True, cl2.network_layer.si.enabled_option_14_1)
        self.assertFalse(cl1_link_14)
        self.assertFalse(cl2_link_14)

        ex_file = record_filename[:-3] + "good.log"
        # first two rows may be reversed
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes", rows=(0, 2),
                                                   strict=False))
        # rows 3 and 4 may be reversed
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes", rows=(2, 4),
                                                   strict=False))
        # the remaining rows must be in order
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes", rows=(4, -1)))
        return

    def test_ex_e_2_fcs_negotiation_constrained(self):
        """
        Annex E
        E.1 16/32-bit FCS negotiation - General case
        """
        ln = "ex_e_2_fcs_negotiation_constrained.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "ex_e_2_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_1_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_1_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        th1 = threading.Thread(target=xid_thread, args=(cl1, AddressField.ALL_STATION_INT,
                                                        logger))
        th1.start()

        while (cl1.expecting_xid_response or
               not cl2.negotiated_identification or
               cl2.expecting_xid_response or
               not cl1.negotiated_identification):
            time.sleep(0.01)

        logger.debug("=" * 80)
        res1 = cl1.setup_data_link(cl1.remote_address)
        self.assertEqual(0, res1)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th1.join()

        logger.debug("link available")

        logger.debug("^"*80)
        msg = b"Hello World!"
        res2 = cl1.write(cl1.remote_address, msg)
        self.assertEqual(12, res2)
        res3 = cl2.read(blocking=True)
        self.assertEqual(msg, res3)

        cl1_link_14 = cl1.network_layer.si.enabled_option_14
        self.assertFalse(cl1_link_14)
        cl2_link_14 = cl2.network_layer.si.enabled_option_14
        self.assertFalse(cl2_link_14)

        # wait for 2 to send RR
        while cl1.network_layer.count_s_frames_received < 1:
            time.sleep(0.01)

        logger.debug("v"*80)
        res4 = cl2.disconnect_data_link(cl2.remote_address)
        self.assertEqual(0, res4)

        # wait for both stations to leave ABM
        while (cl1.get_data_link_status() != operational_mode.ADM or
               cl2.get_data_link_status() != operational_mode.ADM):
            time.sleep(0.1)

        # send a Test message to verify the FCS has switched back to 16-bit
        logger.debug("t"*80)
        res5 = cl1.test(cl1.remote_address, blocking=True)
        self.assertEqual(cl1.SUCCESS, res5[0])

        self._wait_for_all_messages(logger, cl1, cl2)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(True, cl1.network_layer.si.enabled_option_14)
        self.assertEqual(True, cl1.network_layer.si.enabled_option_14_1)
        self.assertEqual(True, cl2.network_layer.si.enabled_option_14)
        self.assertEqual(True, cl2.network_layer.si.enabled_option_14_1)

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return


if __name__ == '__main__':
    unittest.main()
