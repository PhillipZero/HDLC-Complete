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
import multiprocessing.context
import os
import queue
import sys
import threading
import time
from multiprocessing.connection import Client
from multiprocessing.connection import Listener
from multiprocessing.connection import wait


def run(do_stop, running, port_l, authkey, read_queue):
    address_l = ('localhost', port_l)

    # print(f"{port_l} thread starting")
    try:
        listener = Listener(address_l, authkey=authkey)
    except OSError as ex:
        print(f"{port_l} exception starting {address_l}", file=sys.stderr)
        do_stop.set()
        raise ex

    running.set()
    while not do_stop.is_set():

        # print(f"{port_l} thread waiting to accept()")
        try:
            with listener.accept() as conn_l:

                # print(f"{port_l} thread recv()ing")
                while not conn_l.closed and not do_stop.is_set():
                    for rr in wait([conn_l], timeout=0.01):
                        try:
                            msg = rr.recv()
                            # Process the received message
                            # print(f"Received: {msg}")
                            read_queue.put(msg)
                        except ConnectionResetError:
                            # print(f"{port_l} connection reset error {address_l}",
                            #       file=sys.stderr)
                            # print(f"{port_l} closing connection 1")
                            conn_l.close()
                            break
                        except EOFError:
                            # print(f"{port_l} EOF error {address_l}",
                            #       file=sys.stderr)
                            # print(f"{port_l} closing connection 2")
                            conn_l.close()
                            break
            # print(f"{port_l} closing connection")
            conn_l.close()
        except multiprocessing.context.AuthenticationError:
            print(f"{port_l} AuthenticationError from connection",
                  file=sys.stderr)
            pass

    # print(f"{port_l} thread exiting")
    listener.close()
    running.clear()
    # print(f"{port_l} thread returning")
    return


class VirtualSerialPortIpc(object):

    BUFFER_SIZE = 4
    LOCK_TIMEOUT_S = 1
    TYPE = "ipc"

    WRITE = 'w'

    DATE_TIME_COL = 0
    SOURCE_COL = 1
    OPERATION_COL = 2
    HEX_DATA_COL = 3
    ASCII_COL = 4

    ANNOYING_BYTES = [b"\x0a", b"\x0d", b"\x2c"]  # /n, /r, comma

    def __init__(self, interface, filename, port, is_server, logger):
        self.interface = interface.replace(",", ".")
        self.filename = filename
        self.port = port
        self.is_server = is_server
        self.virtual = VirtualSerialPortIpc.TYPE
        self.logger = logger

        assert self.filename != "", ("VirtualSerialPortIpc filename cannot be "
                                     "empty")
        # self._filename_lock = self.filename + ".lock"
        # print(f"opened VirtualSerialPortIpc {self.interface}, using "
        #       f"{self.filename}")

        self.is_open = False
        self._byte_counts = 0
        self._replacement_index = 0
        self._replacement_byte_indexes = []
        self._replacement_byte_values = []
        self._seek_loc = 0
        self._count_read_messages = 0

        self._run_thread = None
        self._conn_cli = None
        self._authkey = ""
        self._messages = []
        self._remote_port = self.port
        if self.is_server:
            self.port += 1
        else:
            self._remote_port = self.port + 1

        # signal to thread to exit
        self._do_stop = threading.Event()
        self._running = threading.Event()
        self._read_queue = queue.Queue()
        return

    def close(self):
        self.is_open = False
        self._byte_counts = 0
        self._replacement_index = 0
        self._replacement_byte_indexes = []
        self._replacement_byte_values = []

        if self._conn_cli:
            # print(f"{self.port} closing client to remote")
            self._conn_cli.close()
            self._conn_cli = None

        # print(f"{self.port} setting do_stop")
        self._do_stop.set()

        if self._running.is_set():
            # try connecting to the local thread, this is only needed if the
            # thread has not yet accepted a connection. If the thread
            # has already accepted a connection this will fail, which is fine.
            try:
                address_cli = ('localhost', self.port)
                lcl_cli = Client(address_cli, authkey=self._authkey)
                # it doesn't matter what we send, the purpose of this
                # connection is to cause the thread to accept() a connection
                # which will cause it to check do_stop event and then exit.
                lcl_cli.send("close")
                lcl_cli.close()
            except ConnectionRefusedError:
                # this is fine, expected even
                pass
            except ConnectionResetError:
                # this is fine, expected even
                pass

        # print(f"{self.port} waiting for running thread to exit")
        # wait for the thread to exit
        while self._running.is_set():
            time.sleep(0.01)

        if self.is_server:
            fname = self.filename
            # fname = f"{fname}.1"
        else:
            fname = ""
            # fname = f"{fname}.0"
        if fname:
            with open(fname, "a") as fd:
                for line in self._messages:
                    # append to the file
                    fd.write(line+"\n")

        # print(f"{self.port} closed")
        return

    def flush(self):
        # all outgoing messages are already sent
        return True

    def open(self):
        self._byte_counts = 0
        self._replacement_index = 0
        self.is_open = True

        self._authkey = bytes(self.filename, "utf-8")[:255]

        self._running.clear()

        fname = self.filename
        if self.is_server:
            fname = f"{fname}.1"
        else:
            fname = f"{fname}.0"
        try:
            os.remove(fname)
        except FileNotFoundError:
            # yay! already removed
            pass

        th = threading.Thread(target=run,
                              args=(self._do_stop, self._running,
                                    self.port, self._authkey, self._read_queue),
                              daemon=True)
        th.start()
        self._run_thread = th
        # wait for the thread to startup
        while not self._do_stop.is_set():
            if self._running.is_set():
                break

        if self._do_stop.is_set():
            self._run_thread = None
            self.is_open = False
            return False

        return True

    def replace_bytes(self, byte_numbers, replacements):
        assert len(byte_numbers) == len(replacements), ("Lists must be the "
                                                        "same length")
        self._replacement_byte_indexes = copy.copy(byte_numbers)
        self._replacement_byte_values = copy.copy(replacements)
        return

    @staticmethod
    def reset_input_buffer():
        return True

    @staticmethod
    def reset_output_buffer():
        """
        Warning: when using real rs232 serial ports, this also caused the input
        buffer to be reset

        :return:
        """
        drop_list = []
        return drop_list

    def read(self, count):
        val = []

        try:
            data = self._read_queue.get_nowait()
            for line in data.split("\n"):
                if line:
                    self._messages.append(line)
        except queue.Empty:
            pass

        if self._count_read_messages >= len(self._messages):
            return val

        for _ in range(count):
            try:
                # line = self._incoming_queue.get_nowait()
                line = self._messages[self._count_read_messages]
                self._count_read_messages += 1
                # print(f"{self.interface}: {ridx} read {iival}")
                parts = line.split(",")
                if (parts[self.SOURCE_COL] != self.interface and
                        parts[self.OPERATION_COL] == self.WRITE):
                    iival = int(parts[self.HEX_DATA_COL], 16)
                    val.append(iival)
                continue
            except queue.Empty:
                break

        return val

    def write(self, value):
        v1 = v2 = 0
        if self._replacement_byte_indexes:
            if (self._byte_counts == self._replacement_byte_indexes[
                    self._replacement_index]):
                new_value = self._replacement_byte_values[
                    self._replacement_index]
                v1 = int.from_bytes(value, "big")
                v2 = int.from_bytes(new_value, "big")
                value = new_value

        if value in self.ANNOYING_BYTES:
            byte_str = ""
        else:
            try:
                byte_str = bytes.decode(value, "utf-8")
            except UnicodeDecodeError:
                byte_str = ""

        if not self._conn_cli:
            address_cli = ('localhost', self._remote_port)
            try:
                self._conn_cli = Client(address_cli, authkey=self._authkey)
            except ConnectionRefusedError:
                self._conn_cli = None
                return 0
            except ConnectionResetError:
                self._conn_cli = None
                return 0
            except multiprocessing.context.AuthenticationError:
                self._conn_cli = None
                return 0

        wline = (f"{datetime.datetime.now()},{self.interface},"
                 f"{self.WRITE},{bytes.hex(value)},{byte_str}")
        try:
            self._conn_cli.send(wline)
        except BrokenPipeError:
            self._conn_cli.close()
            self._conn_cli = None
            return 0
        self._messages.append(wline)

        if self._replacement_byte_indexes:
            if (self._byte_counts == self._replacement_byte_indexes[
                        self._replacement_index]):
                if self.logger:
                    self.logger.debug(f"VirtualSerialPortIpc {self.interface}: "
                        f"replacing byte number "
                        f"{self._replacement_byte_indexes[self._replacement_index]}, "
                        f"0x{v1:0x} with 0x{v2:0x}, may cause FCS failure")
                self._replacement_index += 1
                # when done, make the upper if test fail,
                # if self._replacement_byte_indexes: <- False
                if self._replacement_index >= len(self._replacement_byte_indexes):
                    self._replacement_byte_indexes = []
        self._byte_counts += 1
        # print(f"{self.interface}: {lidx} wrote {value}")
        return 1

    pass
