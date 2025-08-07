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
import os

import serial
import threading

from iso13239 import hdlc_client
from iso13239 import system_information
from iso13239 import serial_interface
from support import serial_port_configuration
from support.test_serial_port import TestSerialPort
from support.virtual_serial_port import VirtualSerialPort
from support.virtual_serial_port_ipc import VirtualSerialPortIpc


class HdlcInterface(object):

    NO_FRAME_FORMAT = -1

    def __init__(self, system_information_filename,
                 serial_port_config_filename, record_filename="",
                 serial_filename="", logger=None, do_stop=None):
        """

        :param system_information_filename:
        :param serial_port_config_filename:
        :param record_filename:
        :param serial_filename:
        :param logger:
        :param do_stop:
        """
        self.logger = logger
        self.si_filename = system_information_filename
        if self.si_filename and not os.path.isfile(self.si_filename):
            self.logger.error(f"Missing system information file: "
                              f"{self.si_filename}")
        self.sp_config_filename = serial_port_config_filename
        if self.sp_config_filename and not os.path.isfile(self.sp_config_filename):
            self.logger.error(f"Missing serfial port configuration file: "
                              f"{self.sp_config_filename}")
        self.record_filename = record_filename
        self.serial_filename = serial_filename
        self.do_stop = do_stop
        if not self.do_stop:
            self.do_stop = threading.Event()
        return

    def create_new_hdlc_client(self, serial_port_index, ipc_port=29874):
        # read in the HDLC system information for the client
        sys_info = system_information.SystemInformation()
        try:
            res = sys_info.read(self.si_filename)
        except FileNotFoundError:
            res = None
        if not res:
            if self.logger:
                self.logger.error(f"Failed to read {self.si_filename}")
            return None
        system_information.verify_system_information(sys_info)

        # read in the serial port configuration file
        spc = serial_port_configuration.SerialPortConfiguration()
        res = spc.read(self.sp_config_filename)
        if not res:
            if self.logger:
                self.logger.error(f"Failed to read {self.sp_config_filename}")
            return None

        serial_type = spc.serial_port_type
        serial_port_name = spc.port_a_name
        is_server = False
        if serial_port_index:
            serial_port_name = spc.port_b_name
            is_server = True

        try:
            if serial_type == VirtualSerialPort.TYPE:
                # VirtualSerialPort uses memory shared within the same processes
                port = VirtualSerialPort(serial_port_name)
            elif serial_type == VirtualSerialPortIpc.TYPE:
                # VirtualSerialPortIpc uses file based IPC
                port = VirtualSerialPortIpc(serial_port_name,
                    self.serial_filename, ipc_port, is_server, self.logger)
            else:
                # Real RS-232 serial ports
                port = TestSerialPort(serial_port_name,
                                      spc.baud_rate,
                                      spc.byte_size,
                                      spc.parity,
                                      spc.stop_bits,
                                      0, xonxoff=False,
                                      rtscts=False, dsrdtr=False,
                                      exclusive=True)
        except ValueError as ex:
            if self.logger:
                self.logger.error(f"Parameter out of range: {ex}")
            return None
        except serial.SerialException as ex:
            if self.logger:
                self.logger.error(f"Device cannot be found or configured: {ex}")
            return None

        inf_id = f"{sys_info.address}"
        si = serial_interface.SerialInterface(self.do_stop, serial_port_name,
                                              port, self.logger,
                                              inf_id, serial_type)
        res = si.open()
        if not res:
            if self.logger:
                self.logger.error(f"Unable to open SerialInterface")
            return None

        client_obj = hdlc_client.HdlcClient(self.do_stop, si, sys_info,
                                            self.logger, self.record_filename)
        return client_obj

    pass  # End of class HdlcInterface
