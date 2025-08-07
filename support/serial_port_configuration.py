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
import sys
import yaml


class SerialPortConfiguration(object):
    DEFAULT_BAUD_RATE = 115200
    DEFAULT_BYTE_SIZE = 8
    DEFAULT_PARITY = "N"
    DEFAULT_STOP_BITS = 1
    DEFAULT_TYPE = "rs232"

    def __init__(self, logger=None):
        self.logger = logger
        self.port_a_name = ""
        self.port_b_name = ""
        self.serial_port_type = SerialPortConfiguration.DEFAULT_TYPE
        self.baud_rate = SerialPortConfiguration.DEFAULT_BAUD_RATE
        self.byte_size = SerialPortConfiguration.DEFAULT_BYTE_SIZE
        self.parity = SerialPortConfiguration.DEFAULT_PARITY
        self.stop_bits = SerialPortConfiguration.DEFAULT_STOP_BITS

    def read(self, filename):
        file_data = ""
        with open(filename, "r") as fd:
            file_data = fd.read()

        data = yaml.load(file_data, yaml.Loader)

        self.baud_rate = data.get("baud_rate",
                                  SerialPortConfiguration.DEFAULT_BAUD_RATE)
        self.byte_size = data.get("byte_size",
                                  SerialPortConfiguration.DEFAULT_BYTE_SIZE)
        self.parity = data.get("parity",
                               SerialPortConfiguration.DEFAULT_PARITY)
        self.stop_bits = data.get("stop_bits",
                                  SerialPortConfiguration.DEFAULT_STOP_BITS)
        self.serial_port_type = data.get("serial_port_type",
                                         SerialPortConfiguration.DEFAULT_TYPE)

        sps = data.get("serial_ports", [])
        if len(sps) != 2:
            err_msg = (f"Must define two serial port 'name's in "
                       f"{filename} -> serial_ports")
            if self.logger:
                self.logger.error(err_msg)
            else:
                print(err_msg, file=sys.stderr)

        names = []
        for entry in sps:
            name = entry.get("name", "")
            if not name:
                err_msg = (f"'name' must defined in "
                           f"{filename} -> serial_ports:")
                if self.logger:
                    self.logger.error(err_msg)
                else:
                    print(err_msg, file=sys.stderr)
                return False
            names.append(name)

        if self.logger:
            self.logger.info(f"read {filename}")

        self.port_a_name = names[0]
        self.port_b_name = names[1]
        return True
