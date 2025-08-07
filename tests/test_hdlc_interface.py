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
import csv
import logging
import os
import queue
import random
import serial
import sys
import threading
import time
import unittest
from unittest import TestCase

sys.path.append('..')
sys.path.append('../iso13239')

from support import hdlc_interface, serial_port_configuration
from iso13239 import hdlc_client
from iso13239 import logging_setup
from iso13239 import operational_mode
from iso13239 import system_information
from iso13239.address_field import AddressField
from iso13239.control_field import ControlField
from iso13239.data_link_layer import DataLinkLayer
from iso13239.frame_format import FrameFormat
from iso13239.network_layer import NetworkLayer
from iso13239.serial_interface import SerialInterface
from support.virtual_serial_port import VirtualSerialPort
from support.virtual_serial_port_ipc import VirtualSerialPortIpc


serial_port_configuration_filename = os.path.join("configs",
                                            "serial_port_configuration_ipc.yml")


# the method reads from the object and echos the data using stream or send
def read_thread(obj, addr, stream=False):
    while not obj.do_stop.is_set():
        read_bytes = obj.recv()
        if read_bytes is None:
            time.sleep(0.1)
        else:
            if stream:
                obj.stream(addr, read_bytes)
            else:
                obj.send(addr, read_bytes)
    return


def setup_thread(cl, addr, running, lgr):
    """
    calls setup_data_link on the object, then exits.
    """
    running.set()
    cl.setup_data_link(addr, blocking=True)
    running.clear()
    lgr.debug(f"Class BAC {cl.si.address} setup_data_link is done")


def xid_thread(cl, addr, lgr):
    """
    calls exchange_identification on the object, then exits.
    """
    cl.exchange_identification(addr, blocking=True)
    lgr.debug(f"Class BAC {cl.si.address}: exchange_identification is done")


class TestHdlcInterface(TestCase):

    ADDRESS = 1
    DO_STOP = threading.Event()

    NO_FRAME_FORMAT = hdlc_interface.HdlcInterface.NO_FRAME_FORMAT

    serial_port_config = None

    ipc_port = 29921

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

        print(f"expected: {expected_msg_list}", file=sys.stderr)
        print(f"received: {test_msg_list}", file=sys.stderr)
        print(f"expected directions: {expected_direction_list}", file=sys.stderr)
        print(f"received directions: {test_direction_list}", file=sys.stderr)
        return False

    def _open_ports(self, system_information_filename1,
                    system_information_filename2, logger,
                    record_filename="", virtual=False):
        global serial_port_configuration_filename

        spc_fname = os.path.join(os.path.dirname(__file__),
                                 serial_port_configuration_filename)
        if not TestHdlcInterface.serial_port_config:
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

        hi = hdlc_interface.HdlcInterface(system_information_filename1,
                                          spc_fname, record_filename,
                                          serial_filename, logger)
        self.cl1 = hi.create_new_hdlc_client(0, TestHdlcInterface.ipc_port)
        if not self.cl1:
            self.assertTrue(False)
        self.cl1.open()

        hi = hdlc_interface.HdlcInterface(system_information_filename2,
                                          spc_fname, record_filename,
                                          serial_filename, logger)
        self.cl2 = hi.create_new_hdlc_client(1, TestHdlcInterface.ipc_port)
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

        TestHdlcInterface.ipc_port += 2

        return self.cl1, self.cl2

    def _open_serial_port(self, serial_index, logger, serial_filename,
                          ipc_port=0):
        TestHdlcInterface.DO_STOP.clear()

        if not TestHdlcInterface.serial_port_config:
            self.serial_port_config = serial_port_configuration.SerialPortConfiguration(logger)
            fname = os.path.join(os.path.dirname(__file__),
                                 serial_port_configuration_filename)
            res = self.serial_port_config.read(fname)
            self.assertTrue(res)
        serial_type = self.serial_port_config.serial_port_type
        serial_interface = self.serial_port_config.port_a_name
        if serial_index:
            serial_interface = self.serial_port_config.port_b_name

        if (serial_type ==
                serial_port_configuration.SerialPortConfiguration.DEFAULT_TYPE):
            if not os.path.exists(serial_interface):
                if logger:
                    logger.info(f"Interface {serial_interface} not found, "
                                f"using virtual_serial_port.py")
                serial_type = VirtualSerialPort.TYPE
            else:
                if logger:
                    logger.info(f"virtual interface requested, "
                                f"using virtual_serial_port.py")

        try:
            if serial_type == VirtualSerialPort.TYPE:
                port = VirtualSerialPort(serial_interface)
            elif serial_type == VirtualSerialPortIpc.TYPE:
                serial_filename = serial_filename.replace(".log", ".serial")
                if os.path.isfile(serial_filename):
                    os.remove(serial_filename)
                is_server = False
                if serial_interface:
                    is_server = True
                port = VirtualSerialPortIpc(serial_interface,
                    serial_filename, ipc_port, is_server, logger)
            else:
                port = serial.Serial(serial_interface,
                                     self.serial_port_config.baud_rate,
                                     self.serial_port_config.byte_size,
                                     self.serial_port_config.parity,
                                     self.serial_port_config.stop_bits,
                                     0, xonxoff=False,
                                     rtscts=False, dsrdtr=False, exclusive=True)
        except ValueError as ex:
            if self.logger:
                self.logger.error(f"Parameter out of range: {ex}")
            return None
        except serial.SerialException as ex:
            if self.logger:
                self.logger.error(f"Device cannot be found or configured: {ex}")
            return None

        si = SerialInterface(TestHdlcInterface.DO_STOP, serial_interface,
                             port, logger, "tst", serial_type)
        si.open()
        self.assertFalse(si.error)

        return si

    @staticmethod
    def _setup_links(logger, cl1, addr, cl2, queue_size=8):
        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl1, addr, is_running, logger))
        th.start()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        # increase the incoming queue size so we don't need to read
        cl1.network_layer._incoming_queue = queue.Queue(maxsize=queue_size)
        cl2.network_layer._incoming_queue = queue.Queue(maxsize=queue_size)

        cl1.network_layer.si.window_size_rx = queue_size
        cl1.network_layer.si.window_size_tx = queue_size
        cl2.network_layer.si.window_size_rx = queue_size
        cl2.network_layer.si.window_size_tx = queue_size

        # put the nodes into testing mode
        cl1.testing_initialize_variables()
        cl2.testing_initialize_variables()

        # wait an indefinite time for the main threads to get blocked waiting
        # for messages.
        while (not cl1.network_layer.test_blocked.is_set() or
               not cl2.network_layer.test_blocked.is_set()):
            time.sleep(0.1)

        th.join()
        return

    def test_01_create_class(self):
        TestHdlcInterface.DO_STOP.clear()

        # Fake serial interface
        lserial = SerialInterface(TestHdlcInterface.DO_STOP, "/dev/null", None)

        si = system_information.SystemInformation()
        si.read("configs/test_config_bcc_opt_1_12_1.yml")

        obj = hdlc_client.HdlcClient(TestHdlcInterface.DO_STOP, lserial, si)
        self.assertIsNotNone(obj)

        TestHdlcInterface.DO_STOP.set()
        return

    def test_02_bcc_random_data_message(self):
        """
        long runtime
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs",
                                    "test_02_bcc_random_data_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        th = threading.Thread(target=read_thread, args=(cl2, cl1.si.address))
        th.start()

        # make the random data reproducible
        random.seed(1)

        # send many random bytes
        raw_send = -1  # -1 message id means it is raw data, do not frame
        random_bytes = b""
        for val in range(0, 256):
            random_bytes += int.to_bytes(val, 1, "big")
        for _ in range(500):
            val = random.randint(0, 255)
            random_bytes += int.to_bytes(val, 1, "big")
        cl1.dll._send_list.append((DataLinkLayer.WRITE, raw_send,
                                   random_bytes, ""))

        # send the test message
        msg = b"hello world"
        res = cl1.send(cl2.si.address, msg)

        random_bytes = b""
        for _ in range(500):
            val = random.randint(0, 255)
            random_bytes += int.to_bytes(val, 1, "big")
        for val in range(255, -1, -1):
            random_bytes += int.to_bytes(val, 1, "big")
        cl1.dll._send_list.append((DataLinkLayer.WRITE, raw_send,
                                   random_bytes, ""))

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()
            if echo_res is None:
                time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_03_bcc_xid_option_1(self):
        ln = "test_03_bcc_xid_option_1.log"
        sif1 = "test_config_bcc_opt_1_12_1.yml"
        sif2 = "test_config_bcc_opt_1_12_2.yml"
        self._test_03(ln, sif1, sif2)
        return

    def test_03_bcc_xid_option_1_sbdpt(self):
        ln = "test_03_bcc_xid_option_1_sbdpt.log"
        sif1 = "test_config_bcc_opt_1_12_16_1.yml"
        sif2 = "test_config_bcc_opt_1_12_16_2.yml"
        self._test_03(ln, sif1, sif2)
        return

    def _test_03(self, log_name, config1, config2):
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        # send the XID message
        user_parameters = b"Hello World"
        user_data = b"Goodbye World"
        res = cl1.exchange_identification(AddressField.ALL_STATION_INT, user_parameters,
                                          user_data)

        while cl1.expecting_xid_response or not cl2.negotiated_identification:
            time.sleep(0.01)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(cl1.SUCCESS, res)
        self.assertIsNotNone(cl1.negotiated_identification)
        self.assertIsNotNone(cl2.negotiated_identification)
        return

    def test_04_bcc_multi_octet_addr_option_7(self):
        ln = "test_04_bcc_multi_octet_addr_option_7.log"
        sif1 = "test_config_bcc_opt_7_1.yml"
        sif2 = "test_config_bcc_opt_7_2.yml"
        self._test_04(ln, sif1, sif2)
        return

    def test_04_bcc_multi_octet_addr_option_7_sbdpt(self):
        ln = "test_04_bcc_multi_octet_addr_option_7_sbdpt.log"
        sif1 = "test_config_bcc_opt_7_16_1.yml"
        sif2 = "test_config_bcc_opt_7_16_2.yml"
        self._test_04(ln, sif1, sif2)
        return

    def _test_04(self, log_name, config1, config2):
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_04_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the test message
        msg = b"hello world"
        res = cl1.send(address2, msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return

    def test_05_bcc_test_option_12(self):
        ln = "test_05_bcc_test_option_12.log"
        sif1 = "test_config_bcc_opt_1_12_1.yml"
        sif2 = "test_config_bcc_opt_1_12_2.yml"
        self._test_05(ln, sif1, sif2)
        return

    def test_05_bcc_test_option_12_sbdpt(self):
        ln = "test_05_bcc_test_option_12_sbdpt.log"
        sif1 = "test_config_bcc_opt_1_12_16_1.yml"
        sif2 = "test_config_bcc_opt_1_12_16_2.yml"
        self._test_05(ln, sif1, sif2)
        return

    def _test_05(self, log_name, config1, config2):
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address2 = cl2.si.address

        # send the test message
        test_message = b"hello world"
        test_res = cl1.test(address2, test_message, blocking=True)

        # clean up and check the result
        cl2.close()
        cl1.close()

        res, addr, msg = test_res
        self.assertEqual(cl1.SUCCESS, res)
        self.assertEqual(address2, addr)
        self.assertEqual(test_message, msg)
        self.assertEqual(1, cl1.network_layer.count_test_written)
        self.assertEqual(1, cl2.network_layer.count_test_received)
        return

    def test_06_bcc_uih_message_option_20(self):
        ln = "test_06_bcc_uih_message_option_20.log"
        sif1 = "test_config_bcc_opt_20_1.yml"
        sif2 = "test_config_bcc_opt_20_2.yml"
        self._test_06(ln, sif1, sif2)
        return

    def test_06_bcc_uih_message_option_20_sbdpt(self):
        ln = "test_06_bcc_uih_message_option_20_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_20_1.yml"
        sif2 = "test_config_bcc_opt_16_20_2.yml"
        self._test_06(ln, sif1, sif2)
        return

    def _test_06(self, log_name, config1, config2):
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_06_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address
        stream = True

        th = threading.Thread(target=read_thread, args=(cl2, address1, stream))
        th.start()

        # send the test message
        msg = b"hello world"
        res = cl1.stream(address2, msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(11, res)
        self.assertEqual(msg, echo_res)
        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return

    def test_07_bcc_message_option_21(self):
        ln = "test_07_bcc_message_option_21.log"
        sif1 = "test_config_bcc_opt_21_1.yml"
        sif2 = "test_config_bcc_opt_21_2.yml"
        self._test_07(ln, sif1, sif2)
        return

    def test_07_bcc_message_option_21_sbdpt(self):
        ln = "test_07_bcc_message_option_21_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_21_1.yml"
        sif2 = "test_config_bcc_opt_16_21_2.yml"
        self._test_07(ln, sif1, sif2)
        return

    def _test_07(self, log_name, config1, config2):
        """
        More than one address field after the opening flag

        Note: this test needs to verify the address field, also the address
        field is probably wrong
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address
        address3 = 3

        th = threading.Thread(target=read_thread, args=(cl2, [address1]))
        th.start()

        # send the test message
        msg = b"hello world"
        res = cl1.send([address2, address3], msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(11, res)
        self.assertEqual(msg, echo_res)
        return

    def test_08_bcc_frame_format_option_22(self):
        ln = "test_08_bcc_frame_format_option_22.log"
        sif1 = "test_config_bcc_opt_22_1.yml"
        sif2 = "test_config_bcc_opt_22_2.yml"
        self._test_08(ln, sif1, sif2)
        return

    def test_08_bcc_frame_format_option_22_sbdpt(self):
        ln = "test_08_bcc_frame_format_option_22_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_1.yml"
        sif2 = "test_config_bcc_opt_16_22_2.yml"
        self._test_08(ln, sif1, sif2)
        return

    def _test_08(self, log_name, config1, config2):
        """
        Support for the frame format 0
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_08_message.log")

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the test message
        msg = b"hello world! (\x7e\xde)"
        res = cl1.send(address2, msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return

    def test_09_bcc_frame_format_option_22(self):
        """
        long runtime
        """
        ln = "test_09_bcc_frame_format_option_22.log"
        sif1 = "test_config_bcc_opt_22_1.yml"
        sif2 = "test_config_bcc_opt_22_2.yml"
        self._test_09(ln, sif1, sif2)
        return

    def test_09_bcc_frame_format_option_22_sbdpt(self):
        """
        long runtime
        """
        ln = "test_09_bcc_frame_format_option_22_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_1.yml"
        sif2 = "test_config_bcc_opt_16_22_2.yml"
        self._test_09(ln, sif1, sif2)
        return

    def _test_09(self, log_name, config1, config2):
        """
        Support for the frame format field in random data
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # make the random data reproducible
        random.seed(1)

        # send many random bytes
        raw_send = -1  # -1 message id means it is raw data, do not frame
        random_bytes = b""
        for val in range(0, 256):
            random_bytes += int.to_bytes(val, 1, "big")
        for _ in range(500):
            val = random.randint(0, 255)
            random_bytes += int.to_bytes(val, 1, "big")
        cl1.dll._send_list.append((DataLinkLayer.WRITE, raw_send,
                                   random_bytes, ""))

        # send the test message
        msg = b"hello world! (\x7e\xde)"
        res = cl1.send(address2, msg)

        # send many random bytes
        raw_send = -1  # -1 message id means it is raw data, do not frame
        random_bytes = b""
        for _ in range(500):
            val = random.randint(0, 255)
            random_bytes += int.to_bytes(val, 1, "big")
        for val in range(255, 0, -1):
            random_bytes += int.to_bytes(val, 1, "big")
        cl1.dll._send_list.append((DataLinkLayer.WRITE, raw_send,
                                   random_bytes, ""))

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_10_bcc_frame_format_1_len_0(self):
        ln = "test_10_bcc_frame_format_1_len_0.log"
        sif1 = "test_config_bcc_opt_22_24_1.yml"
        sif2 = "test_config_bcc_opt_22_24_2.yml"
        self._test_10(ln, sif1, sif2)
        return

    def test_10_bcc_frame_format_1_len_0_sbdpt(self):
        ln = "test_10_bcc_frame_format_1_len_0_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_24_1.yml"
        sif2 = "test_config_bcc_opt_16_22_24_2.yml"
        # AssertionError: Seven-bit data path transparency cannot be used
        # with Option 24 - no bit or octet insertion
        with self.assertRaises(AssertionError):
            self._test_10(ln, sif1, sif2)
        return

    def _test_10(self, log_name, config1, config2):
        """
        Testing frame format 1 with zero length message
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the test message
        msg = b""
        res = cl1.send(address2, msg)

        echo_res = None
        while echo_res is None:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_11_bcc_frame_format_0_len_0(self):
        ln = "test_11_bcc_frame_format_0_len_0.log"
        sif1 = "test_config_bcc_opt_22_23_1.yml"
        sif2 = "test_config_bcc_opt_22_23_2.yml"
        self._test_11(ln, sif1, sif2)
        return

    def test_11_bcc_frame_format_0_len_0_sbdpt(self):
        ln = "test_11_bcc_frame_format_0_len_0_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_23_1.yml"
        sif2 = "test_config_bcc_opt_16_22_23_2.yml"
        self._test_11(ln, sif1, sif2)
        return

    def _test_11(self, log_name, config1, config2):
        """
        Testing zero length message in frame format 0
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the test message
        msg = b""
        res = cl1.send(address2, msg)

        echo_res = None
        while echo_res is None:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_12_bcc_frame_format_0_len_128(self):
        ln = "test_12_bcc_frame_format_0_len_128.log"
        sif1 = "test_config_bcc_opt_22_23_1.yml"
        sif2 = "test_config_bcc_opt_22_23_2.yml"
        self._test_12(ln, sif1, sif2)
        return

    def test_12_bcc_frame_format_0_len_128_sbdpt(self):
        ln = "test_12_bcc_frame_format_0_len_128_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_23_1.yml"
        sif2 = "test_config_bcc_opt_16_22_23_2.yml"
        self._test_12(ln, sif1, sif2)
        return

    def _test_12(self, log_name, config1, config2):
        """
        Send a message too long for frame format 0
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address2 = cl2.si.address

        # send the test message, too long for frame format 0
        msg = b"z" * 123
        res = cl1.send(address2, msg, blocking=True)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(cl1.MESSAGE_TOO_LONG, res)
        return

    def test_13_bcc_frame_format_2_segmented(self):
        """
        long runtime
        """
        ln = "test_13_bcc_frame_format_2_segmented.log"
        sif1 = "test_config_bcc_opt_22_23_26_1.yml"
        sif2 = "test_config_bcc_opt_22_23_26_2.yml"
        self._test_13(ln, sif1, sif2)
        return

    def test_13_bcc_frame_format_2_segmented_sbdpt(self):
        """
        long runtime
        """
        ln = "test_13_bcc_frame_format_2_segmented_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_22_23_26_1.yml"
        sif2 = "test_config_bcc_opt_16_22_23_26_2.yml"
        self._test_13(ln, sif1, sif2)
        return

    def _test_13(self, log_name, config1, config2):
        """
        Format 2 sending long message that requires segmentation
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # 22=frame format field, 23=segmentation, 26=hcs
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the test message, make it slightly longer than one frame
        msg = b"hello world! "
        min_len = 2047
        msg = msg * ((min_len // len(msg)) + 1)
        msg = msg + b" EOM"
        res = cl1.send(address2, msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv(blocking=True)
            if not echo_res:
                time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_14_flow_control_transparency(self):
        """
        Tests Option 15.2 - flow control transparency
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs",
                                    "test_14_flow_control_transparency.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_14_message.log")

        # 15.2=Flow-control transparency
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_152_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_152_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename)

        address2 = cl2.si.address

        # close port 2 and open raw serial port
        cl2.close()
        si = self._open_serial_port(1, logger, record_filename,
                                    TestHdlcInterface.ipc_port-2)

        # create the message, send every possible byte
        msg = b""
        for val in range(0, 256):
            msg += int.to_bytes(val, 1, "big")

        res = cl1.send(address2, msg)
        self.assertEqual(len(msg), res)

        msg_expected = (b'\x7e\x02\x7d\x33'  # flag, addr, control
                        b'\x00\x01\x02\x03\x04\x05\x06\x07'
                        b'\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f'
                        b'\x10\x7d\x31\x12\x7d\x33\x14\x15\x16\x17'
                        b'\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f'
                        b'\x20\x21\x22\x23\x24\x25\x26\x27'
                        b'\x28\x29\x2a\x2b\x2c\x2d\x2e\x2f'
                        b'\x30\x31\x32\x33\x34\x35\x36\x37'
                        b'\x38\x39\x3a\x3b\x3c\x3d\x3e\x3f'
                        b'\x40\x41\x42\x43\x44\x45\x46\x47'
                        b'\x48\x49\x4a\x4b\x4c\x4d\x4e\x4f'
                        b'\x50\x51\x52\x53\x54\x55\x56\x57'
                        b'\x58\x59\x5a\x5b\x5c\x5d\x5e\x5f'
                        b'\x60\x61\x62\x63\x64\x65\x66\x67'
                        b'\x68\x69\x6a\x6b\x6c\x6d\x6e\x6f'
                        b'\x70\x71\x72\x73\x74\x75\x76\x77'
                        b'\x78\x79\x7a\x7b\x7c\x7d\x5d\x7d\x5e\x7f'  # esc-flag
                        b'\x80\x81\x82\x83\x84\x85\x86\x87'
                        b'\x88\x89\x8a\x8b\x8c\x8d\x8e\x8f'  
                        b'\x90\x7d\xb1\x92\x7d\xb3\x94\x95\x96\x97'
                        b'\x98\x99\x9a\x9b\x9c\x9d\x9e\x9f'
                        b'\xa0\xa1\xa2\xa3\xa4\xa5\xa6\xa7'
                        b'\xa8\xa9\xaa\xab\xac\xad\xae\xaf'
                        b'\xb0\xb1\xb2\xb3\xb4\xb5\xb6\xb7'
                        b'\xb8\xb9\xba\xbb\xbc\xbd\xbe\xbf'
                        b'\xc0\xc1\xc2\xc3\xc4\xc5\xc6\xc7'
                        b'\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf'
                        b'\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd7'
                        b'\xd8\xd9\xda\xdb\xdc\xdd\xde\xdf'
                        b'\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7'
                        b'\xe8\xe9\xea\xeb\xec\xed\xee\xef'
                        b'\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf7'
                        b'\xf8\xf9\xfa\xfb\xfc\xfd\xfe\xff'
                        b'\x66\x4b\x7e')  # csum, csum, flag

        msg_rcvd = bytes()
        while len(msg_rcvd) < len(msg_expected):
            ii = si.read()
            if ii is None:
                # logger.info("read None")
                time.sleep(0.01)
                continue
            msg_rcvd += ii.to_bytes(1, "big")

        try:
            for ii in range(len(msg_rcvd)):
                if msg_rcvd[ii] != msg_expected[ii]:
                    print(f"{ii} {hex(msg_rcvd[ii])} sb: {hex(msg_expected[ii])}  <- wrong")
                # else:
                #     print(f"{ii} {hex(msg_rcvd[ii])} sb: {hex(msg_expected[ii])}")
        finally:
            TestHdlcInterface.DO_STOP.set()

            # clean up and check the result
            cl1.close()
            si.close()

        self.assertEqual(msg_rcvd, msg_expected)
        return

    def test_15_control_character_transparency(self):
        """
        Tests Option 15.2 - control character transparency
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs",
                                    "test_15_control_character_transparency.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_15_message.log")

        # 15.2=Flow-control transparency
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_153_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_153_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename)

        address2 = cl2.si.address

        # close port 2 and open raw serial port
        cl2.close()
        si = self._open_serial_port(1, logger, record_filename,
                                    TestHdlcInterface.ipc_port-2)

        # create the message, send every possible byte
        msg = b""
        for val in range(0, 256):
            msg += int.to_bytes(val, 1, "big")

        res = cl1.send(address2, msg)
        self.assertEqual(len(msg), res)

        msg_expected = (b'\x7e\x7d\x22\x7d\x33'  # flag, addr, control
                        b'\x7d\x20\x7d\x21\x7d\x22\x7d\x23\x7d\x24\x7d\x25'
                        b'\x7d\x26\x7d\x27'
                        b'\x7d\x28\x7d\x29\x7d\x2a\x7d\x2b\x7d\x2c\x7d\x2d'
                        b'\x7d\x2e\x7d\x2f'
                        b'\x7d\x30\x7d\x31\x7d\x32\x7d\x33\x7d\x34\x7d\x35'
                        b'\x7d\x36\x7d\x37'
                        b'\x7d\x38\x7d\x39\x7d\x3a\x7d\x3b\x7d\x3c\x7d\x3d'
                        b'\x7d\x3e\x7d\x3f'
                        b'\x20\x21\x22\x23\x24\x25\x26\x27'
                        b'\x28\x29\x2a\x2b\x2c\x2d\x2e\x2f'
                        b'\x30\x31\x32\x33\x34\x35\x36\x37'
                        b'\x38\x39\x3a\x3b\x3c\x3d\x3e\x3f'
                        b'\x40\x41\x42\x43\x44\x45\x46\x47'
                        b'\x48\x49\x4a\x4b\x4c\x4d\x4e\x4f'
                        b'\x50\x51\x52\x53\x54\x55\x56\x57'
                        b'\x58\x59\x5a\x5b\x5c\x5d\x5e\x5f'
                        b'\x60\x61\x62\x63\x64\x65\x66\x67'
                        b'\x68\x69\x6a\x6b\x6c\x6d\x6e\x6f'
                        b'\x70\x71\x72\x73\x74\x75\x76\x77'
                        # esc-flag
                        b'\x78\x79\x7a\x7b\x7c\x7d\x5d\x7d\x5e\x7d\x5f' 
                        b'\x7d\xa0\x7d\xa1\x7d\xa2\x7d\xa3\x7d\xa4\x7d\xa5'
                        b'\x7d\xa6\x7d\xa7'
                        b'\x7d\xa8\x7d\xa9\x7d\xaa\x7d\xab\x7d\xac\x7d\xad'
                        b'\x7d\xae\x7d\xaf'  
                        b'\x7d\xb0\x7d\xb1\x7d\xb2\x7d\xb3\x7d\xb4\x7d\xb5'
                        b'\x7d\xb6\x7d\xb7'
                        b'\x7d\xb8\x7d\xb9\x7d\xba\x7d\xbb\x7d\xbc\x7d\xbd'
                        b'\x7d\xbe\x7d\xbf'
                        b'\xa0\xa1\xa2\xa3\xa4\xa5\xa6\xa7'
                        b'\xa8\xa9\xaa\xab\xac\xad\xae\xaf'
                        b'\xb0\xb1\xb2\xb3\xb4\xb5\xb6\xb7'
                        b'\xb8\xb9\xba\xbb\xbc\xbd\xbe\xbf'
                        b'\xc0\xc1\xc2\xc3\xc4\xc5\xc6\xc7'
                        b'\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf'
                        b'\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd7'
                        b'\xd8\xd9\xda\xdb\xdc\xdd\xde\xdf'
                        b'\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7'
                        b'\xe8\xe9\xea\xeb\xec\xed\xee\xef'
                        b'\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf7'
                        b'\xf8\xf9\xfa\xfb\xfc\xfd\xfe\x7d\xdf'
                        b'\x66\x4b\x7e')  # csum, csum, flag

        last_len = 0
        msg_rcvd = bytes()
        logger.info(f"expecting message length={len(msg_expected)}")
        while len(msg_rcvd) < len(msg_expected):
            ii = si.read()
            if ii is None:
                if len(msg_rcvd) != last_len:
                    logger.info(f"read None, received length={len(msg_rcvd)}")
                continue
            msg_rcvd += ii.to_bytes(1, "big")
            last_len = len(msg_rcvd)

        try:
            for ii in range(len(msg_rcvd)):
                if msg_rcvd[ii] != msg_expected[ii]:
                    print(f"{ii} {hex(msg_rcvd[ii])} sb: {hex(msg_expected[ii])}  <- wrong")
                # else:
                #     print(f"{ii} {hex(msg_rcvd[ii])} sb: {hex(msg_expected[ii])}")
        finally:
            TestHdlcInterface.DO_STOP.set()

            # clean up and check the result
            cl1.close()
            si.close()

        self.assertEqual(msg_rcvd, msg_expected)
        return

    def test_16_abort_sequence(self):
        """
        Test abort sequence
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs",
                                    "test_16_abort_sequence.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send goodbye world with an abort sequence
        msg = b'\x7e\x02\x03goodbye \x7d\x7eworld\xe2\x8d\x7e'
        sp = cl1.dll.serial_port
        if sp.logger:
            sp.logger.debug(f"sending message -1, {msg}")
        for iib in msg:
            sp.write(iib)

        # send the test message
        msg = b"hello world"
        res = cl1.send(address2, msg)

        # read back whatever cl2 echoed
        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        abort_msg_cnt = cl2.dll.error_message_aborted_count[FrameFormat.BASIC]

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(1, abort_msg_cnt)
        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_17_bcc_option_24(self):
        """
        Test Option 24 - no bit or octet insertion
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs",
                                    "test_17_bcc_option_24.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_22_24_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_22_24_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        all_bytes = b""
        for val in range(0, 256):
            all_bytes += int.to_bytes(val, 1, "big")

        # send the test message (header, data, fcs)
        # send it as raw data to ensure no transparency mechanisms are used
        msg = b'\x7e\x81\x06\x02\x03' + all_bytes + b'e\x9b\x7e'
        sp = cl1.serial_interface
        logger.debug(f"sending message -1, {msg}")
        for iib in msg:
            sp.write(iib)

        echo_res = None
        while echo_res is None:
            echo_res = cl1.recv()
            if not echo_res:
                time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(all_bytes, echo_res)
        return

    def test_18_bcc_frame_format_3(self):
        ln = "test_18_bcc_frame_format_3.log"
        sif1 = "test_config_bcc_opt_21_22_23_26_ff3_1.yml"
        sif2 = "test_config_bcc_opt_21_22_23_26_ff3_2.yml"
        self._test_18(ln, sif1, sif2)
        return

    def test_18_bcc_frame_format_3_sbdpt(self):
        ln = "test_18_bcc_frame_format_3_sbdpt.log"
        sif1 = "test_config_bcc_opt_16_21_22_23_26_ff3_1.yml"
        sif2 = "test_config_bcc_opt_16_21_22_23_26_ff3_2.yml"
        self._test_18(ln, sif1, sif2)
        return

    def _test_18(self, log_name, config1, config2):
        """
        Format 3 multiple-address fields
        """
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # 21=multiple-address fields, 22=frame format field, 23=segmentation,
        # 26=hcs
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread,
                              args=(cl2, [address1, address2]))
        th.start()

        # send the test message to two addresses
        msg = b"hello world! EOM"
        res = cl1.send([address2, address1], msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(len(msg), res)
        self.assertEqual(msg, echo_res)
        return

    def test_19_bcc_uih_message_option_20_extra_bits(self):
        ln = "test_19_bcc_uih_message_option_20_extra_bits.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_20_bits21_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_20_bits21_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        stream = True
        th = threading.Thread(target=read_thread, args=(cl2, address1, stream))
        th.start()

        # send the test message
        msg = b"hello world"
        res = cl1.stream(address2, msg)

        echo_res = bytes()
        while not echo_res:
            echo_res = cl1.recv()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(11, res)
        self.assertEqual(msg, echo_res)
        return

    def test_20_bcc_option_6_poll(self):
        ln = "test_20_bcc_option_6_poll.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_6_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_6_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        try:
            for response_required in [True, False]:
                for dest_addr in [address2, AddressField.ALL_STATION_INT]:
                    cl2.poll_received = False

                    # send the poll
                    res = cl1.poll(dest_addr, response_required)

                    while not cl2.poll_received:
                        time.sleep(0.002)

                    self.assertEqual(cl1.SUCCESS, res)
                    self.assertEqual(True, cl2.poll_received)
        finally:
            # clean up and check the result
            cl2.close()
            cl1.close()

            th.join()

        return

    def test_21_bcc_option_5(self):
        ln = "test_21_bcc_option_5.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # 5: RIM/SIM
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_5_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bcc_opt_5_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the request initialization
        res = cl1.request_initialization()
        if res == cl1.SUCCESS:
            while (cl1.get_data_link_status() != cl1.si.operational_mode or
                   cl2.get_data_link_status() != cl2.si.operational_mode):
                time.sleep(0.1)

            res2 = cl2.read()
        else:
            res2 = "failed"

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(cl1.SUCCESS, res)
        self.assertEqual(None, res2)
        self.assertEqual([1], cl2.initialization_requests)
        self.assertEqual(1, cl1.network_layer.count_request_initialization_written)
        self.assertEqual(1, cl1.network_layer.count_set_initialization_received)
        self.assertEqual(1, cl2.network_layer.count_request_initialization_received)
        self.assertEqual(1, cl2.network_layer.count_set_initialization_written)
        return

    def test_23_bac_system_failure(self):
        ln = "test_23_bac_system_failure.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        # set the system_failure on cl2
        cl2.system_failure = True

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        # send the request initialization
        res_sf = cl2.setup_data_link(address1, blocking=True)
        res = cl1.setup_data_link(address2, blocking=True)

        cl1_mode = cl1.get_data_link_status()

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(cl2.SYSTEM_FAILURE, res_sf)
        self.assertEqual(cl1.FAILED, res)
        self.assertEqual(operational_mode.ADM, cl1_mode)
        return

    def test_25_bac_disconnect(self):
        ln = "test_25_bac_disconnect.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertEqual(0, res1)
        th.join()

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        # send the I frame message
        for ii in range(1):
            msg = bytes(f"Hello World {ii}", "utf-8")
            msg2 = bytes(f"Goodbye World {ii}", "utf-8")
            res2 = cl1.write(address2, msg)
            self.assertEqual(len(msg), res2)
            _ = cl2.write(address1, msg2)
            res3 = cl2.read(blocking=True)
            logger.debug(f"cl2 read {res3}")
            self.assertEqual(msg, res3)
            res23 = cl1.read(blocking=True)
            self.assertEqual(msg, res3)
            logger.debug(f"cl1 read {res23}")
            self.assertEqual(msg2, res23)

        # # make sure cl1 received the ACK from cl2
        # while (len(cl1.network_layer._write_i_frame_timeouts) > 0 or
        #        len(cl2.network_layer._write_i_frame_timeouts) > 0):
        #     logger.debug("cl1 waiting for ACK")
        #     time.sleep(1.0)
        #
        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        res4 = cl1.disconnect_data_link(address2, blocking=True)
        self.assertEqual(0, res4)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        self.assertEqual(operational_mode.ADM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ADM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        cl2.close()
        cl1.close()
        # join after the close, read_thread must be done
        th.join()
        return

    def test_26_bac_rnr_to_rr(self):
        """
        RNR to RR

        This test works by 1 writing to 2 and filling up 2's incoming queue.
        """
        ln = "test_26_bac_rnr_to_rr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        # complete the setup thread
        th.join()

        logger.debug("start sending ...")
        logger.debug("="*80)

        def blocking_write_thread(cl, addr, running):
            running.set()
            # send the I frame message
            for iii in range(cl.si.window_size_tx + 1):
                msgt = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msgt) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msgt.decode() + " " +
                             "="*dash_cnt)
                res1t = cl.write(addr, msgt)
                res2t = cl.read(blocking=False)
                self.assertEqual(len(msgt), res1t)
                self.assertEqual(None, res2t)
                time.sleep(0.1)
            running.clear()

        logger.info(f"cl1 writing {cl1.si.window_size_tx + 1} frames ...")
        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        logger.debug("cl1 waiting for blocking_write_thread to start...")
        while not is_running_2.is_set():
            time.sleep(0.1)

        # make sure cl1 received the RNR from cl2
        logger.debug("cl1 waiting for cl1 to receive RNR from cl2...")
        while cl1.network_layer.count_receive_not_ready_received == 0:
            logger.info("cl1 waiting for receive not ready")
            time.sleep(1.0)

        # start reading on cl2, should resume the blocked write on cl1
        logger.debug("cl2 starting reads...")
        for ii in range(cl2.si.window_size_tx + 1):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        th2.join()

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_27_bac_option_18(self):
        ln = "test_27_bac_option_18.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_18_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_18_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(cl.si.window_size_tx + 1):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg)
                res2a = cl.read(blocking=False)
                self.assertEqual(len(msg), res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # make sure cl1 received the RNR from cl2
        while cl1.network_layer.count_receive_not_ready_received == 0:
            logger.debug("cl1 waiting for receive not ready")
            time.sleep(0.1)

        # start reading on cl2, should resume the blocked write on cl1
        for ii in range(cl2.si.window_size_tx + 1):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        th.join()
        th2.join()

        logger.debug("v"*80)
        disc_msg = b"Goodbye"
        res4 = cl1.disconnect_data_link(address2, disc_msg, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(len(disc_msg) + 2, res4)
        return

    def test_28_bac_option_19(self):
        """
        Option 19 - information field added to mode setting commands
        :return:
        """
        ln = "test_28_bac_option_19.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        cb_called = threading.Event()
        cb_called.clear()
        cb_iff = None

        def my_data_link_setup_callback(iff):
            cb_called.set()
            nonlocal cb_iff
            cb_iff = iff
            # print("my callback called", file=sys.stderr)
            # print(f"iff={iff}", file=sys.stderr)
            return

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_19_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_19_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address2 = cl2.si.address

        cl2.set_data_link_setup_callback(my_data_link_setup_callback)

        # send the request initialization
        setup_msg = b"Call me"
        res1 = cl1.setup_data_link(address2, message=setup_msg, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(cl.si.window_size_tx + 1):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg)
                res2a = cl.read(blocking=False)
                self.assertEqual(len(msg), res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # make sure cl1 received the RNR from cl2
        while cl1.network_layer.count_receive_not_ready_received == 0:
            logger.debug("cl1 waiting for receive not ready")
            time.sleep(1.0)

        # start reading on cl2, should resume the blocked write on cl1
        for ii in range(cl2.si.window_size_tx + 1):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        th2.join()

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(43, res1)
        self.assertEqual(0, res4)
        self.assertEqual(setup_msg, cb_iff.user_data)
        self.assertTrue(cb_called.is_set())
        return

    def test_29_bac_option_14_1_32_bit_fcs(self):
        ln = "test_29_bac_option_14_1_32_bit_fcs.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_19_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_141_19_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 2

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg)
                res2a = cl.read(blocking=False)
                self.assertEqual(len(msg), res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        th.join()
        th2.join()

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(35, res1)
        self.assertEqual(0, res4)
        return

    def test_30_bac_option_14_2_8_bit_fcs(self):
        ln = "test_30_bac_option_14_2_8_bit_fcs.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_142_19_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_142_19_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 2

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg)
                res2a = cl.read(blocking=False)
                self.assertEqual(len(msg), res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        th.join()
        th2.join()

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(35, res1)
        self.assertEqual(0, res4)
        return

    def test_31_bac_option_9_no_i_frame_commands(self):
        ln = "test_31_bac_option_9_no_i_frame_commands.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_9_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_9_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 2

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg)
                res2a = cl.read(blocking=False)
                self.assertEqual(cl.network_layer.PROTOCOL_OPTION_ERROR, res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            cl2_msg = cl2.read(blocking=False)
            self.assertEqual(None, cl2_msg)

        th.join()
        th2.join()

        self.assertEqual(msg_count,
                         cl1.network_layer.error_dropped_i_frame_command_count)

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_32_bac_option_8_no_i_frame_response(self):
        ln = "test_32_bac_option_8_no_i_frame_response.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_8_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_8_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 1

        def blocking_write_thread(cl, addr1, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.debug("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                # create an I frame control field
                control = ControlField(ControlField.I_FORMAT,
                                       poll_bit=1,
                                       send_sequence_number=iii,
                                       receive_sequence_number=0)

                # build the frames - more than one if segmentation is used
                frame = b""
                res2a = 0
                frames = cl.dll.hdlc_frame.build_frame(addr1, control, msg,
                    frame_format=cl.dll.using_frame_format)
                for ff in range(len(frames)):
                    frame = frames[ff]
                    logger.debug(f"Write Thread {cl.si.address}:  sending i "
                                 f"frame "
                                 f"{ff}, {control}: {binascii.hexlify(frame)}")
                    cl.network_layer.dll.blocking = True
                    res2a = cl.network_layer.dll.write(1, frame)

                self.assertEqual(len(frame), res2a)
                time.sleep(0.1)
            running.clear()
            logger.debug(f"Write Thread {cl.si.address}:  exiting")

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address1, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        while cl2.network_layer.error_dropped_i_frame_response_count == 0:
            time.sleep(0.1)
            cl2_msg = cl2.read(blocking=False)
            self.assertEqual(None, cl2_msg)

        self.assertEqual(1,
                         cl2.network_layer.error_dropped_i_frame_response_count)

        th.join()
        th2.join()

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_33_bac_option_10_1_sn_mod_128(self):
        """
        long runtime
        """
        ln = "test_33_bac_option_10_1_sn_mod_128.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_101_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertTrue(res1 >= 0)

        while (cl1.network_layer.operational_mode != operational_mode.ABM or
               cl2.network_layer.operational_mode != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 128 + 2

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msgii = bytes(f"H-{iii}", "utf-8")
                ex_msgii = bytes(f"G-{iii}", "utf-8")
                dash_cnt = int((80 - len(msgii) - 2) / 2)
                logger.info("="*dash_cnt + " " + msgii.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msgii)
                self.assertEqual(len(msgii), res1a)
                res1b = cl1.read(blocking=True)
                self.assertEqual(ex_msgii, res1b)
                time.sleep(0.001)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            msg = bytes(f"G-{ii}", "utf-8")
            ex_msg = bytes(f"H-{ii}", "utf-8")
            res2a = cl2.write(address1, msg)
            self.assertEqual(len(msg), res2a)
            res2b = cl2.read(blocking=True)
            self.assertEqual(ex_msg, res2b)

        th.join()
        th2.join()

        while (cl1.network_layer.count_i_frames_received < 130 or
               cl2.network_layer.count_i_frames_received < 130 or
               cl1.network_layer.count_receive_ready_received < 1 or
               cl2.network_layer.count_receive_ready_received < 1 or
               cl1.network_layer._last_received_n_r < 2 or
               cl2.network_layer._last_received_n_r < 2):
            logger.info(f"cl1.network_layer.count_receive_ready_received="
                        f"{cl1.network_layer.count_receive_ready_received}")
            logger.info(f"cl2.network_layer.count_receive_ready_received="
                        f"{cl2.network_layer.count_receive_ready_received}")
            logger.info(f"cl1.network_layer._last_received_n_r="
                        f"{cl1.network_layer._last_received_n_r}")
            logger.info(f"cl2.network_layer._last_received_n_r="
                        f"{cl2.network_layer._last_received_n_r}")
            time.sleep(0.5)

        # record ending values for testing after the objects have been closed
        cl1_v_s = cl1.network_layer.v_s
        cl1_n_r = cl1.network_layer._last_received_n_r
        cl1_v_r = cl1.network_layer.v_r

        cl2_v_s = cl2.network_layer.v_s
        cl2_n_r = cl2.network_layer._last_received_n_r
        cl2_v_r = cl2.network_layer.v_r

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(1, cl1_v_s)
        self.assertEqual(2, cl1_n_r)
        self.assertEqual(2, cl1_v_r)

        self.assertEqual(1, cl2_v_s)
        self.assertEqual(2, cl2_n_r)
        self.assertEqual(2, cl2_v_r)

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_34_bac_option_10_2_sn_mod_32768(self):
        """
        long runtime

        :return:
        """
        ln = "test_34_bac_option_10_2_sn_mod_32768.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_102_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_102_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertTrue(res1 >= 0)

        while (cl1.network_layer.operational_mode != operational_mode.ABM or
               cl2.network_layer.operational_mode != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        # after the data link is setup, change the sequence number to 2 below
        # the max to verify the rollover works correctly
        jump = 32768 - 2
        cl1.network_layer.v_s += jump
        cl2.network_layer.v_r += jump
        cl1.network_layer._last_received_n_r += jump
        cl1.network_layer._checkpoint_n_r += jump

        msg_count = 4

        # this thread writes the messages, prints fancy output.
        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"H-{iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                log_msg = "="*dash_cnt + " " + msg.decode() + " " + "="*dash_cnt
                if len(log_msg) < 80:
                    log_msg = log_msg + ("=" * (80-len(log_msg)))
                logger.debug(log_msg)
                if iii % 100 == 0:
                    logger.info(log_msg)
                res1a = cl.write(addr2, msg, blocking=True)
                self.assertEqual(len(msg), res1a)
                time.sleep(0.001)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"H-{ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)

        logger.error('expect error message "no V(S)=32765"')

        th.join()
        th2.join()

        while (cl2.network_layer.count_i_frames_received < msg_count or
               cl1.network_layer.count_receive_ready_received < 1 or
               cl1.network_layer.count_s_frames_received < 1):
            time.sleep(0.5)
            print(f"cl2.network_layer.count_i_frames_received="
                  f"{cl2.network_layer.count_i_frames_received}")
            print(f"cl1.network_layer.count_receive_ready_received="
                  f"{cl1.network_layer.count_receive_ready_received}")
            print(f"cl1.network_layer.count_s_frames_received="
                  f"{cl1.network_layer.count_s_frames_received}")

        cl1_v_s = cl1.network_layer.v_s
        cl1_l_n_r = cl1.network_layer._last_received_n_r
        cl2_v_r = cl2.network_layer.v_r

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(1, cl1_v_s)
        self.assertEqual(2, cl1_l_n_r)
        self.assertEqual(2, cl2_v_r)
        self.assertEqual(39, res1)
        self.assertEqual(0, res4)
        return

    def test_35_bac_option_10_3_sn_mod_2147483648(self):
        ln = "test_35_bac_option_10_3_sn_mod_2147483648.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_103_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_103_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertEqual(39, res1)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        # set initial v_s, v_r, _last_received_n_r and _checkpoint_n_r
        _ = cl1.write(address2, b"1 Start")
        _ = cl2.write(address1, b"2 Start")
        _ = cl1.read(blocking=True)
        _ = cl2.read(blocking=True)

        while (cl1.network_layer.count_receive_ready_received < 1 or
               cl2.network_layer.count_receive_ready_received < 1 or
               cl1.network_layer.count_i_frames_received < 1 or
               cl2.network_layer.count_i_frames_received < 1):
            time.sleep(0.001)

        # after the data link is setup, change the sequence number to 2 below
        # the max to verify the rollover works correctly
        logger.debug(f"Changing values: ")
        logger.debug(f"  cl1.network_layer.v_s={cl1.network_layer.v_s}")
        logger.debug(f"  cl1.network_layer.v_r={cl1.network_layer.v_r}")
        logger.debug(f"  cl1.network_layer._last_received_n_r="
                     f"{cl1.network_layer._last_received_n_r}")
        logger.debug(f"  cl1.network_layer._checkpoint_n_r="
                     f"{cl1.network_layer._checkpoint_n_r}")
        logger.debug(f"  cl2.network_layer.v_s={cl2.network_layer.v_s}")
        logger.debug(f"  cl2.network_layer.v_r={cl2.network_layer.v_r}")
        logger.debug(f"  cl2.network_layer._last_received_n_r="
                     f"{cl2.network_layer._last_received_n_r}")
        logger.debug(f"  cl2.network_layer._checkpoint_n_r="
                     f"{cl2.network_layer._checkpoint_n_r}")
        jump = 2147483648 - 3
        cl1.network_layer.v_s += jump
        cl1.network_layer.v_r += jump
        cl1.network_layer._last_received_n_r += jump
        cl1.network_layer._checkpoint_n_r += jump
        cl2.network_layer.v_s += jump
        cl2.network_layer.v_r += jump
        cl2.network_layer._last_received_n_r += jump
        cl2.network_layer._checkpoint_n_r = cl2.network_layer._last_received_n_r
        logger.debug(f"New values: ")
        logger.debug(f"  cl1.network_layer.v_s={cl1.network_layer.v_s}")
        logger.debug(f"  cl1.network_layer.v_r={cl1.network_layer.v_r}")
        logger.debug(f"  cl1.network_layer._last_received_n_r="
                     f"{cl1.network_layer._last_received_n_r}")
        logger.debug(f"  cl1.network_layer._checkpoint_n_r="
                     f"{cl1.network_layer._checkpoint_n_r}")
        logger.debug(f"  cl2.network_layer.v_s={cl2.network_layer.v_s}")
        logger.debug(f"  cl2.network_layer.v_r={cl2.network_layer.v_r}")
        logger.debug(f"  cl2.network_layer._last_received_n_r="
                     f"{cl2.network_layer._last_received_n_r}")
        logger.debug(f"  cl2.network_layer._checkpoint_n_r="
                     f"{cl2.network_layer._checkpoint_n_r}")

        msg_count = 4

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msg = bytes(f"Hello World {iii}", "utf-8")
                dash_cnt = int((80 - len(msg) - 2) / 2)
                logger.info("="*dash_cnt + " " + msg.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msg, blocking=True)
                logger.info(f"{msg.decode()} sent")
                res2a = cl.read(blocking=False)
                logger.info(f"{msg.decode()} read")
                self.assertEqual(len(msg), res1a)
                self.assertEqual(None, res2a)
                time.sleep(0.1)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            cl2_msg = cl2.read(blocking=True)
            ex_msg = bytes(f"Hello World {ii}", "utf-8")
            self.assertEqual(ex_msg, cl2_msg)
        self.assertEqual(1, cl1.network_layer.v_s)
        self.assertEqual(2, cl2.network_layer.v_r)

        th.join()
        th2.join()

        while cl1.network_layer.count_s_frames_received < 4:
            time.sleep(0.5)
            print(f"cl1.network_layer.count_s_frames_received="
                  f"{cl1.network_layer.count_s_frames_received}")
        self.assertEqual(2, cl1.network_layer._last_received_n_r)

        logger.debug("v"*80)
        res4 = cl1.disconnect_data_link(address2, blocking=True)
        self.assertEqual(0, res4)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up
        cl2.close()
        cl1.close()
        return

    def test_36_bac_setup_data_link_callback(self):
        ln = "test_36_bac_setup_data_link_callback.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_19_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_19_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        th = threading.Thread(target=read_thread, args=(cl2, address1))
        th.start()

        user_param = b"user parameters"
        msg = b"user data"

        # send the request initialization
        res = cl1.setup_data_link(address2, user_param, msg, blocking=True)

        while cl2.data_link_setup_complete_count == 0:
            logger.info("waiting for data link setup ...")
            time.sleep(0.1)

        self.assertEqual(operational_mode.ABM,
                         cl1.network_layer.operational_mode)
        self.assertEqual(operational_mode.ABM,
                         cl2.network_layer.operational_mode)

        # clean up and check the result
        cl2.close()
        cl1.close()

        th.join()

        self.assertEqual(65, res)
        return

    def test_37_bac_option_13_request_disconnect(self):
        ln = "test_37_bac_option_13_request_disconnect.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_13_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_13_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        callback_called = False
        disconnect_destination = -1

        def my_request_disconnect_callback(destination):
            # print(f"my request disconnect called for {destination}",
            #       file=sys.stderr)
            nonlocal callback_called
            nonlocal disconnect_destination
            callback_called = True
            disconnect_destination = destination
            return True

        cl2.set_request_disconnect_callback(my_request_disconnect_callback)

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertTrue(res1 >= 0)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 1

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msgii = bytes(f"H-{iii}", "utf-8")
                ex_msgii = bytes(f"G-{iii}", "utf-8")
                dash_cnt = int((80 - len(msgii) - 2) / 2)
                logger.info("="*dash_cnt + " " + msgii.decode() + " " +
                             "="*dash_cnt)
                res1a = cl.write(addr2, msgii)
                self.assertEqual(len(msgii), res1a)
                res1b = cl1.read(blocking=True)
                self.assertEqual(ex_msgii, res1b)
                time.sleep(0.001)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            msg = bytes(f"G-{ii}", "utf-8")
            ex_msg = bytes(f"H-{ii}", "utf-8")
            res2a = cl2.write(address1, msg)
            self.assertEqual(len(msg), res2a)
            res2b = cl2.read(blocking=True)
            self.assertEqual(ex_msg, res2b)

        th.join()
        th2.join()

        logger.debug("v"*80)
        res4 = cl1.request_disconnect(blocking=True)

        while (cl1.network_layer.operational_mode != operational_mode.ADM or
               cl2.network_layer.operational_mode != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        self.assertEqual(True, callback_called)
        self.assertEqual(1, disconnect_destination)
        return

    def test_38_bac_frmr(self):
        ln = "test_38_bac_frmr.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_13_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_13_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertTrue(res1 >= 0)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 1

        def blocking_write_thread(cl, addr2, running):
            running.set()
            # send the I frame message
            for iii in range(msg_count):
                msgii = bytes(f"H-{iii}", "utf-8")
                ex_msgii = bytes(f"G-{iii}", "utf-8")
                dash_cnt = int((80 - len(msgii) - 2) / 2)
                lmsgii = ("="*dash_cnt + " " + msgii.decode() + " " +
                          "="*dash_cnt)
                logger.info(lmsgii + "="*(80 % len(lmsgii)))
                res1a = cl.write(addr2, msgii)
                self.assertEqual(len(msgii), res1a)
                res1b = cl.read(blocking=True)
                self.assertEqual(ex_msgii, res1b)
                time.sleep(0.001)
            running.clear()

        is_running_2 = threading.Event()
        th2 = threading.Thread(target=blocking_write_thread,
                               args=(cl1, address2, is_running_2))
        th2.start()
        while not is_running_2.is_set():
            time.sleep(0.1)

        # start reading on cl2
        for ii in range(msg_count):
            msg = bytes(f"G-{ii}", "utf-8")
            ex_msg = bytes(f"H-{ii}", "utf-8")
            res2a = cl2.write(address1, msg)
            self.assertEqual(len(msg), res2a)
            res2b = cl2.read(blocking=True)
            self.assertEqual(ex_msg, res2b)

        # advance cl1 two more writes
        cl1.write(address2, b"write 1")
        cl1.write(address2, b"write 2")
        cl2.read(blocking=True)
        cl2.read(blocking=True)

        cl1.flush()
        cl2.flush()

        th.join()
        th2.join()

        # this is needed to ensure the FRMR is generated. without this wait
        # it is possible for cl2 to still be waiting for an ACK
        while cl2.network_layer._last_received_n_r != 1:
            time.sleep(0.01)

        msg = bytes("===== FRMR ", "utf-8")
        logger.info(msg.decode() * int(80/len(msg)) + "=" * int(80 % len(msg)))
        # generate a frmr by changing the n(r)
        cl1.network_layer.v_r -= 1
        logger.info(f"changed cl1.network_layer.v_r={cl1.network_layer.v_r}")

        cl1.write(address2, b"should generate frmr")

        logger.info("*** waiting for frmr to be received")
        while cl1.network_layer.count_frmr_received < 1:
            time.sleep(0.001)

        logger.info("*** check if 1 can write... ")
        # 1 check if i frames are still transmitting
        cl1.write(address2, b"write 3")
        cl2.read(blocking=True)

        logger.info("*** check if 2 can write... ")
        # 2 check if i frames are still transmitting
        cl2.write(address2, b"write 4")
        cl1.read(blocking=True)

        logger.debug("v"*80)
        res4 = cl1.request_disconnect()

        logger.info("*** waiting for cl2 to disconnect... ")
        while cl2.network_layer.operational_mode != operational_mode.ADM:
            time.sleep(0.1)

        # wait for the stations to disconnect
        logger.info("*** waiting for cl1 to disconnect... ")
        while cl1.network_layer.operational_mode != operational_mode.ADM:
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_39_bac_frmr_with_rset(self):
        ln = "test_39_bac_frmr_with_rset.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_11_13_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_11_13_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger)

        address1 = cl1.si.address
        address2 = cl2.si.address

        is_running = threading.Event()
        th = threading.Thread(target=setup_thread,
                              args=(cl2, address1, is_running, logger))
        th.start()
        while not is_running.is_set():
            time.sleep(0.1)

        # send the request initialization
        res1 = cl1.setup_data_link(address2, blocking=True)
        self.assertTrue(res1 >= 0)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th.join()
        logger.debug("start sending ...")
        logger.debug("="*80)

        msg_count = 4
        for ii in range(msg_count):
            logger.info(f"*** 1 write {ii} ...")
            _tmp = bytearray(f"1 write {ii}", "utf-8")
            cl1.write(address2, _tmp)
            logger.info(f"*** 2 read {ii} ...")
            cl2.read(blocking=True)

            logger.info(f"*** 2 write {ii} ...")
            _tmp = bytearray(f"2 write {ii}", "utf-8")
            cl2.write(address1, _tmp)
            logger.info(f"*** 1 read {ii} ...")
            cl1.read(blocking=True)

        cl1.flush()
        cl2.flush()

        # wait for all messages to be ACKed so the log file is not
        # interleaving pre-FRMR messages with post-FRMR
        logger.info("*** waiting for i frames to be received ...")
        # wait for the i frames to be received
        while (cl1.network_layer.count_i_frames_received < msg_count or
               cl2.network_layer.count_i_frames_received < msg_count or
               cl1.network_layer.count_s_frames_received < 1 or
               cl2.network_layer.count_s_frames_received < 1):
            logger.debug(f"cl1.network_layer.count_i_frames_received="
                         f"{cl1.network_layer.count_i_frames_received}")
            logger.debug(f"cl2.network_layer.count_i_frames_received="
                         f"{cl2.network_layer.count_i_frames_received}")
            logger.debug(f"cl1.network_layer.count_s_frames_received="
                         f"{cl1.network_layer.count_s_frames_received}")
            logger.debug(f"cl2.network_layer.count_s_frames_received="
                         f"{cl2.network_layer.count_s_frames_received}")
            time.sleep(1.0)

        # cause the frame error
        msg = bytes("===== FRMR ", "utf-8")
        logger.info(msg.decode() * int(80/len(msg)) + "=" * int(80 % len(msg)))
        logger.debug("State Variables for cl1:")
        logger.debug(f"  cl1.v_s={cl1.network_layer.v_s}")
        logger.debug(f"  cl1.v_r={cl1.network_layer.v_r}")
        logger.debug(f"  cl1._last_received_n_r="
                     f"{cl1.network_layer._last_received_n_r}")
        logger.debug(f"  cl1._checkpoint_n_r="
                     f"{cl1.network_layer._checkpoint_n_r}")
        logger.debug(f"  cl1._checkpoint_n_s="
                     f"{cl1.network_layer._checkpoint_n_s}")
        logger.debug("State Variables for cl2:")
        logger.debug(f"  cl1.v_s={cl2.network_layer.v_s}")
        logger.debug(f"  cl2.v_r={cl2.network_layer.v_r}")
        logger.debug(f"  cl2._last_received_n_r="
                     f"{cl2.network_layer._last_received_n_r}")
        logger.debug(f"  cl2._checkpoint_n_r="
                     f"{cl2.network_layer._checkpoint_n_r}")
        logger.debug(f"  cl2._checkpoint_n_s="
                     f"{cl2.network_layer._checkpoint_n_s}")
        # generate a frmr by changing the n(r)
        cl2.network_layer.v_r -= 1
        logger.info(f"*** changed cl2.network_layer.v_r"
                    f"={cl2.network_layer.v_r}")

        tst_msg = b"should generate frmr"
        cl1.write(address2, tst_msg)

        logger.info("*** waiting for frmr to be received")
        while cl2.network_layer.count_frmr_received < 1:
            time.sleep(0.001)

        logger.info("*** check if 1 can write... ")
        # 1 check if i frames are still transmitting
        msg1 = b"write 3"
        cl1.write(address2, msg1)
        in_msg1 = cl2.read(blocking=True)

        logger.info("*** check if 2 can write... ")
        # 2 check if i frames are still transmitting
        msg2 = b"write 4"
        cl2.write(address2, msg2)
        in_msg2 = cl1.read(blocking=True)

        logger.debug("v"*80)
        res4 = cl1.request_disconnect()

        logger.info("*** waiting for cl2 to disconnect... ")
        while cl2.network_layer.operational_mode != operational_mode.ADM:
            time.sleep(0.1)

        # wait for the stations to disconnect
        logger.info("*** waiting for cl1 to disconnect... ")
        while cl1.network_layer.operational_mode != operational_mode.ADM:
            time.sleep(0.1)

        # clean up and check the result
        cl2.close()
        cl1.close()

        self.assertEqual(msg1, in_msg1)
        self.assertEqual(msg2, in_msg2)
        self.assertEqual(0, res1)
        self.assertEqual(0, res4)
        return

    def test_40_bac_option_3_3_srej_retransmitted_i_frames_are_lost(self):
        """
        Extends B.10.3 I frame recovery when retransmitted i frames are lost
        to test span lists used with option 3.3, also requires using option
        10.2 (extended sequence numbers)
        """
        ln = "test_40_bac_option_3_3_srej_retransmitted_i_frames_are_lost.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", ln)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_40_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        si_filename1 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_33_101_1.yml")
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs",
                                    "test_config_bac_opt_33_101_2.yml")

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename,
                                    virtual=True)

        address2 = cl2.si.address

        # set the error bytes
        cl1.network_layer.dll.serial_port.port.replace_bytes([11, 35, 47, 59,
                                                              71, 111],
                                                             [b'\x00'] * 6)

        self._setup_links(logger, cl1, address2, cl2, 10)

        logger.debug("=" * 80)
        logger.debug("link available")

        msg3 = b"drop1"
        msg4 = b"hello"
        msg5 = b"drop2"
        msg6 = b"drop3"
        msg6a = b"drop4"
        msg6b = b"drop5"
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

        # message 6a
        cl1.testing_allow_next_outgoing(address2, msg6a)

        # message 6b
        cl1.testing_allow_next_outgoing(address2, msg6b)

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
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=0, N(R)=2, Info=<3-5>")

        # send message 3
        cl1.testing_allow_next_outgoing(msg=msg3)

        # B read in message 3
        cl2.testing_allow_next_incoming(msg3)

        # A read in message SREJ-2
        cl1.testing_allow_next_incoming(b"SREJ, F=0, N(R)=2, Info=<3-5>")

        # B send SREJ-3
        cl2.testing_allow_next_outgoing(msg=b"SREJ, F=1, N(R)=2, Info=<3-5>")
        in_msg3 = cl2.read(blocking=True)
        in_msg4 = cl2.read(blocking=True)

        # re-send message 5
        cl1.testing_allow_next_outgoing(msg=msg5)

        # re-send message 6
        cl1.testing_allow_next_outgoing(msg=msg6)

        # re-send message 6a
        cl1.testing_allow_next_outgoing(msg=msg6a)

        # re-send message 6b
        cl1.testing_allow_next_outgoing(msg=msg6b)

        # A read in message SREJ-3
        cl1.testing_allow_next_incoming(b"SREJ, F=1, N(R)=2, Info=<3-5>")

        # B read in message 6
        cl2.testing_allow_next_incoming(msg6)

        # B read in message 6a
        cl2.testing_allow_next_incoming(msg6a)

        # B read in message 6b
        cl2.testing_allow_next_incoming(msg6b)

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
        cl2.testing_allow_next_outgoing(msg=b"RR, F=1, N(R)=8")
        in_msg5 = cl2.read(blocking=True)
        in_msg6 = cl2.read(blocking=True)
        in_msg6a = cl2.read(blocking=True)
        in_msg6b = cl2.read(blocking=True)
        in_msg7 = cl2.read(blocking=True)
        in_msg8 = cl2.read(blocking=True)

        # A read in message RR
        cl1.testing_allow_next_incoming(b"RR, F=1, N(R)=8")

        # B read in message 9
        cl2.testing_allow_next_incoming(msg9)

        # take the nodes out of testing mode
        logger.debug(f"*** out of test mode")
        cl1.network_layer.test_enabled.clear()
        cl2.network_layer.test_enabled.clear()

        in_msg9 = cl2.read(blocking=True)

        while (cl1.network_layer.count_s_frames_received < 6 or
               cl2.network_layer.count_i_frames_received < 7):
            time.sleep(0.1)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(msg3, in_msg3)
        self.assertEqual(msg4, in_msg4)
        self.assertEqual(msg5, in_msg5)
        self.assertEqual(msg6, in_msg6)
        self.assertEqual(msg6a, in_msg6a)
        self.assertEqual(msg6b, in_msg6b)
        self.assertEqual(msg7, in_msg7)
        self.assertEqual(msg8, in_msg8)
        self.assertEqual(msg9, in_msg9)

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename))
        return

    def test_41_bac_ff_negotiation(self):
        log_name = "test_41_bac_ff_negotiation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_41_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        config1 = "test_config_bac_opt_1_ff_neg_1.yml"
        config2 = "test_config_bac_opt_1_ff_neg_2.yml"
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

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

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th1.join()
        th2.join()

        logger.debug("link available")

        cl1_using_ff = cl1.network_layer.dll.using_frame_format
        cl2_using_ff = cl2.network_layer.dll.using_frame_format

        logger.debug("^"*80)
        msg = b"Hello World!"
        res2 = cl1.write(cl1.remote_address, msg)
        res3 = cl2.read(blocking=True)

        logger.debug("v"*80)
        res4 = cl2.disconnect_data_link(cl2.remote_address)

        # wait for both stations to leave ABM
        while (cl1.network_layer.dll.using_frame_format != FrameFormat.UNKNOWN or
               cl2.network_layer.dll.using_frame_format != FrameFormat.UNKNOWN):
            time.sleep(0.1)

        # send a Test message to verify the FCS has switched back to 16-bit
        logger.debug("t"*80)

        cl1_not_using_ff = cl1.network_layer.dll.using_frame_format
        cl2_not_using_ff = cl2.network_layer.dll.using_frame_format

        res5 = cl1.test(cl1.remote_address, blocking=True)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(2, cl1_using_ff)
        self.assertEqual(2, cl2_using_ff)
        self.assertEqual(FrameFormat.UNKNOWN, cl1_not_using_ff)
        self.assertEqual(FrameFormat.UNKNOWN, cl2_not_using_ff)
        self.assertEqual(0, res1)
        self.assertEqual(12, res2)
        self.assertEqual(msg, res3)
        self.assertEqual(0, res4)
        self.assertEqual(cl1.SUCCESS, res5[0])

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

    def test_42_bac_ff_negotiation_constrained(self):
        log_name = "test_42_bac_ff_negotiation_constrained.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_42_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        config1 = "test_config_bac_opt_1_ff_neg_1.yml"
        config2 = "test_config_bac_opt_1_ff_neg_2.yml"
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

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

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th1.join()

        logger.debug("link available")

        cl1_using_ff = cl1.network_layer.dll.using_frame_format
        cl2_using_ff = cl2.network_layer.dll.using_frame_format

        logger.debug("^"*80)
        msg = b"Hello World!"
        res2 = cl1.write(cl1.remote_address, msg)
        res3 = cl2.read(blocking=True)

        logger.debug("v"*80)
        res4 = cl2.disconnect_data_link(cl2.remote_address)

        # wait for both stations to leave ABM
        while (cl1.get_data_link_status() != operational_mode.ADM or
               cl2.get_data_link_status() != operational_mode.ADM):
            time.sleep(0.1)

        # send a Test message to verify the FCS has switched back to 16-bit
        logger.debug("t" * 80)

        # flush ensures the disconnect data link is complete before we read
        # the frame format
        cl1.flush()
        cl2.flush()

        cl1_not_using_ff = cl1.network_layer.dll.using_frame_format
        cl2_not_using_ff = cl2.network_layer.dll.using_frame_format

        res5 = cl1.test(cl1.remote_address, blocking=True)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(2, cl1_using_ff)
        self.assertEqual(2, cl2_using_ff)
        self.assertEqual(FrameFormat.UNKNOWN, cl1_not_using_ff)
        self.assertEqual(FrameFormat.UNKNOWN, cl2_not_using_ff)
        self.assertEqual(0, res1)
        self.assertEqual(12, res2)
        self.assertEqual(msg, res3)
        self.assertEqual(0, res4)
        self.assertEqual(cl1.SUCCESS, res5[0])

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return

    def test_43_bac_addr_negotiation(self):
        log_name = "test_43_bac_addr_negotiation.log"
        log_filename = os.path.join(os.path.dirname(__file__), "logs", log_name)
        record_filename = os.path.join(os.path.dirname(__file__), "logs",
                                       "test_43_message.log")
        logger = logging_setup.setup_logging("unittest", log_filename, console_output=False)
        logger.setLevel(logging.DEBUG)

        # use the same config file for both to force unique id and address
        # collision
        config1 = "test_config_bac_opt_1_0.yml"
        config2 = config1
        si_filename1 = os.path.join(os.path.dirname(__file__), "configs", config1)
        si_filename2 = os.path.join(os.path.dirname(__file__), "configs", config2)

        random.seed(1)

        cl1, cl2 = self._open_ports(si_filename1, si_filename2, logger,
                                    record_filename=record_filename)

        # set the addresses to the same value to test address resolution
        logger.debug("?"*80)
        logger.debug("changing addresses to force collision")
        same_addr = 2
        cl1.si.address = same_addr
        cl1.network_layer.all_addresses = ([cl1.si.address,
                                            AddressField.ALL_STATION_INT] +
                                           cl1.si.group_address_list)
        cl1.dll.si.address = same_addr
        cl2.si.address = same_addr
        cl2.network_layer.all_addresses = ([cl2.si.address,
                                            AddressField.ALL_STATION_INT] +
                                           cl2.si.group_address_list)
        cl2.dll.si.address = same_addr

        th1 = threading.Thread(target=xid_thread,
                               args=(cl1, AddressField.ALL_STATION_INT, logger))
        th1.start()

        while (cl1.expecting_xid_response or
               not cl2.negotiated_identification or
               cl2.expecting_xid_response or
               not cl1.negotiated_identification):
            time.sleep(0.01)

        logger.debug("=" * 80)
        res1 = cl1.setup_data_link(cl1.remote_address)

        # wait for both stations to enter ABM
        while (cl1.get_data_link_status() != operational_mode.ABM or
               cl2.get_data_link_status() != operational_mode.ABM):
            time.sleep(0.1)

        th1.join()

        logger.debug("link available")

        logger.debug("^"*80)
        msg = b"Hello World!"
        res2 = cl1.write(cl1.remote_address, msg)
        res3 = cl2.read(blocking=True)

        logger.debug("v"*80)
        res4 = cl2.disconnect_data_link(cl2.remote_address)

        # wait for both stations to leave ABM
        while (cl1.get_data_link_status() != operational_mode.ADM or
               cl2.get_data_link_status() != operational_mode.ADM):
            time.sleep(0.1)

        # clean up and check the results
        logger.debug("closing")
        cl2.close()
        cl1.close()

        self.assertEqual(0, res1)
        self.assertEqual(12, res2)
        self.assertEqual(msg, res3)
        self.assertEqual(0, res4)

        ex_file = record_filename[:-3] + "good.log"
        self.assertTrue(self._compare_message_logs(ex_file, record_filename,
                                                   column="bytes"))
        return

    pass


if __name__ == '__main__':
    unittest.main()
