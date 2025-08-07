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
import time

from iso13239 import class_designations
from iso13239 import command_encodings
from iso13239 import data_link_layer
from iso13239 import data_station_role as dsr
from iso13239 import network_layer as nl
from iso13239 import operational_mode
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
from iso13239.system_information import SystemInformation


class HdlcClient(object):

    IN_PROGRESS = nl.NetworkLayer.IN_PROGRESS
    PROTOCOL_OPTION_ERROR = nl.NetworkLayer.PROTOCOL_OPTION_ERROR
    REMOTE_DISCONNECTED = nl.NetworkLayer.REMOTE_DISCONNECTED
    CONNECTION_FAILED = nl.NetworkLayer.CONNECTION_FAILED
    MESSAGE_TOO_LONG = nl.NetworkLayer.MESSAGE_TOO_LONG
    SYSTEM_FAILURE = nl.NetworkLayer.SYSTEM_FAILURE
    FAILED = nl.NetworkLayer.FAILED
    SUCCESS = nl.NetworkLayer.SUCCESS

    HDLC_NOT_READY = "HDLC Client Not Ready"

    def __init__(self, do_stop, serial_interface, system_information,
                 logger=None, record_filename=""):
        """

        :param do_stop:
        :param serial_interface:
        :param system_information:
        :param address:
        :param logger:
        :param record_filename:
        """
        self.do_stop = do_stop
        self.serial_interface = serial_interface
        self.system_information = system_information
        self.si = self.system_information
        self.group_address_list = self.si.group_address_list
        self.logger = logger
        self.record_filename = record_filename

        self.dll = None
        self.network_layer = None
        self.blocking = False

        self.remote_address = AddressField.NO_STATION_INT

        # to not log the same message repeatedly
        self._already_logged = False

        if self.si.enabled_option_1:
            self.negotiated_identification = None
            self.exchange_identification_callback = None
            self.exchange_identification_requested_address = 0
            self.expecting_xid_response = False

        if self.si.enabled_option_5:
            if self.si.station_role in [dsr.PRIMARY, dsr.PEER, dsr.COMBINED]:
                self.initialization_requests = []

        if self.si.enabled_option_6:
            if self.si.station_role in [dsr.SECONDARY, dsr.PEER, dsr.COMBINED]:
                self.poll_received = False

        if self.si.enabled_option_13:
            # callback for option 13 to notify the station when a Request
            # Disconnect frame is received
            self.request_disconnect_callback = None

        if self.si.enabled_option_18:
            # callback used for option 18 information from DISC comamnd, UA
            # and DM responses
            self.data_link_disconnect_callback = None

        if self.si.enabled_option_19:
            # callback used for option 19 to pass information from the
            # mode setting commands
            self.data_link_setup_callback = None

        # callback counters
        self.data_link_disconnect_complete_count = 0
        self.data_link_setup_complete_count = 0
        self.disconnect_requested_count = 0

    def _get_ready_to_receive(self):
        return self.network_layer.ready_to_receive

    def _set_ready_to_receive(self, val):
        if not val:
            self.network_layer.receive_not_ready_list.append(self.HDLC_NOT_READY)
            self.network_layer.ready(False)
        else:
            try:
                self.network_layer.receive_not_ready_list.remove(
                    self.HDLC_NOT_READY)
            except ValueError:
                pass
            if self.network_layer.ready_to_receive:
                self.network_layer.ready()

        return

    ready_to_receive = property(_get_ready_to_receive, _set_ready_to_receive)

    def _get_system_failure(self):
        return self.network_layer.system_failure

    def _set_system_failure(self, val):
        self.network_layer.system_failure = val

    system_failure = property(_get_system_failure, _set_system_failure)

    def close(self):
        """
        closes connections.

        Note: this call must be idempotent, that means everything called
        from this call must also be idenpotent.

        :return:
        """
        self.do_stop.set()

        if self.network_layer:
            while self.network_layer.running.is_set():
                time.sleep(0.01)
            self.network_layer.join()

        if self.dll:
            while self.dll.running.is_set():
                time.sleep(0.01)
            self.dll.join()

        self.serial_interface.close()

    def default_data_link_disconnect_callback(self, information):
        """
        Called when option 18 is used. Callback used to pass the Information
        contained in the DISC command or UI, DM response

        :param information:
        :return:
        """
        if self.logger:
            self.logger.info(f"Client {self.si.address}: default "
                             f"option 18 callback, disconnect data "
                             f"link received information={information}")
        self.data_link_disconnect_complete_count += 1
        return

    def default_data_link_setup_callback(self, information):
        """
        Called when option 19 is used. Callback used to pass the Information
        contained in the mode setting command

        :param information:
        :return:
        """
        if self.logger:
            self.logger.info(f"Client {self.si.address}: default "
                             f"option 19 callback, setup data "
                             f"link received information={information}")
        self.data_link_setup_complete_count += 1
        return

    def default_exchange_identification_callback(self, address, identification):
        """
        Used by Option 1

        This method can/should be overridden and customed by the user,
        it is called by the network_layer when an XID command frame is
        received by a SECONDARY/COMBINED

        A secondary/combined station receiving an XID
        command shall action the XID command in any mode, unless a FRMR
        exists or a UA response to a mode setting command is waiting for
        transmission.

        Create an XID response containing acceptable configuration
        information and send the response back to the PRIMARY/COMBINED

        :return:
        """
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: "
                              f"default XID command callback from {address}, "
                              f"identification={identification}")

        if not identification:
            self.logger.error(f"Client {self.si.address}: "
                              f"received XID command with no information")
            return None

        hdlcp = self._select_acceptance_information(identification)

        # creating the AddressResolution
        dll1 = DataLinkLayerField(self.si,
                                  AddressResolution.GROUP_IDENTIFIER,
                                  AddressResolution(self.si.unique_identifier,
                                                    self.si.address))

        # put the HdlcParametersGroup into a DLL field
        dll2 = DataLinkLayerField(self.system_information,
            HdlcParametersGroup.GROUP_IDENTIFIER, hdlcp)

        user_params = b"custom_params"
        udp = UserDefinedParametersGroup(user_params)
        dll4 = DataLinkLayerField(self.system_information,
            UserDefinedParametersGroup.GROUP_IDENTIFIER, udp)

        user_data = b"custom_user_data"

        accepted = InformationField(self.system_information, [dll1, dll2, dll4],
                                    InformationField.GENERAL_PURPOSE_XID_FI,
                                    user_data)

        self.negotiated_identification = accepted
        self.remote_address = address

        return accepted

    def default_exchange_identification_response_callback(self, address,
                                                          identification):
        """
        Used by Option 1, an empty XID response is used to request an XID
        command/response exchange.

        This method can/should be overridden and customed for PRIMARY,
        PEER or COMBINED stations.

        The identification field contains the accepted configuration

        :param address:
        :param identification:
        :return:
        """
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: "
                              f"default XID response callback from {address}, "
                              f"identification={identification}")

        if self.si.station_role not in [dsr.PRIMARY, dsr.PEER, dsr.COMBINED]:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: "
                  f"incorrect station role to receive XID response")
            return

        # 5.5.3.4.7 if we are not expecting an XID response, this is an
        # unsolicited response which can be sent by a secondary/combined at
        # any time and is used to request an XID exchange
        if not self.expecting_xid_response:
            self.exchange_identification_requested_address = address
            if self.logger:
                self.logger.debug(f"Client {self.si.address}: "
                    f"not expecting XID response, {address} requesting XID "
                    f"command")
            return
        else:
            # we are expecting an XID response, but there was no information
            # field. This is probably an error, but could be an XID response
            # collision
            if not identification:
                self.exchange_identification_requested_address = address
                if self.logger:
                    self.logger.error(f"Client {self.si.address}: "
                        f"received empty XID response")
                return

        self.negotiated_identification = identification
        self.expecting_xid_response = False
        self.remote_address = address
        # the XID information is used and set during the set mode command
        return

    def default_request_disconnect_received_callback(self, destination):
        """
        Called when option 13 is used. Callback used to notify the station a
        Request Disconnect frame was received

        The receiver can deny the request by returning False. If they return
        True the network layer will send a DISC command to the destination.

        :return: True if the disconnect request is approved, False otherwise
        """
        if self.logger:
            self.logger.info(f"Client {self.si.address}: default "
                f"option 13 callback, Request Disconnect from {destination}")
        self.disconnect_requested_count += 1
        return True  # or False to deny the request

    def default_request_initialization_callback(self, address):
        """
        Used by Option 5, a secondary/combined station is requesting
        initialization and will reset its state variables to zero.

        :return: True to proceed with SIM command, False to abort
        """
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: "
                              f"default RIM response callback from {address}")
        self.initialization_requests.append(address)
        return True

    def default_poll_received_callback(self, address, poll_bit):
        """
        Used by Option 6, a secondary/combined station which receives a UP
        command. If the poll_bit is set to 1 the secondary/combined station
        shall respond with at least one i/ui frame, the last frame having the F
        bit set to 1.

        If the poll_bit is set to 0 station may or may not respond, if the
        station responds all responses shall have the F bit set to 0. A
        secondary/combined station responding to a P bit set to 0 shall
        respond when:

        a) it has a i/ui frame to send
        b) it has an i frame to resend because it did not receive an ACK
        c) it has received but not ACKed i frame(s)
        d) it has received but not responded to an XID or TEST command
        e) it has an exception condition or change of status that has not
           been reported
        f) it has a status that has to be reported again

        :param address:
        :param poll_bit:
        :return:
        """
        self.poll_received = True
        if self.logger:
            self.logger.info(f"Client {self.si.address}: Poll received from "
                              f"{address}, poll_bit={poll_bit}")
        return

    def disconnect_data_link(self, destination, msg=b"", blocking=False):
        """
        6.12.4.1.2 Disconnecting the data link

        Either combined station may disconnect the data link. It shall send
        the DISC coomand and start a response time-out function. The other
        combined station, in an operational mode, upon receiving a DISC
        command, shall send a UA response and enter the disconnected mode (
        ADM). If the other station is already in disconnected mode, it shall
        send the DM response. The initiating station upon receiving a UA or
        DM response shall stop the time-out function.

        :param destination:
        :param msg:
        :param blocking:
        :return:
        """
        if self.logger:
            self.logger.info(f"Client {self.si.address}: disconnect data link "
                             f"...")

        return self.network_layer.disconnect_data_link(destination, msg,
                                                       blocking=blocking)

    def exchange_identification(self, address, include_information=True,
                                user_parameters=b"", user_data=b"",
                                blocking=False):
        """
        5.5.3.3.11 Exchange Identification (XID) command/response

        The XID command is used to cause the addressed secondary/combined
        station to:
        1) identify itself
        2) optionally, provide the primary/combined station identification

        Information field is optional with an XID command

        :param address: destination address to send command, local address to
            send a response
        :param include_information: True to include information field in the
            XID frame, False otherwise
        :param user_parameters:
        :param user_data:
        :param blocking:
        :return:
        """
        if not self.si.enabled_option_1:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: XID command/response "
                                  f"not supported")
            return self.PROTOCOL_OPTION_ERROR

        if not self.network_layer:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Not Open")
            return self.FAILED

        if address == self.si.address:  # response
            if self.si.station_role not in [dsr.SECONDARY, dsr.TRIBUTARY,
                                            dsr.PEER, dsr.COMBINED]:
                if self.logger:
                    self.logger.error(f"Client {self.si.address}: must be a SECONDARY, "
                      f"PEER or COMBINED station to send XID response")
                return self.FAILED
        else:  # address != self.si.address: command
            if self.si.station_role not in [dsr.PRIMARY, dsr.PEER,
                                            dsr.COMBINED]:
                if self.logger:
                    self.logger.error(f"Client {self.si.address}: must be a PRIMARY, "
                        f"PEER or COMBINED station to send XID command")
                return self.FAILED
            if self.logger:
                self.logger.debug(f"Client {self.si.address}: Sending XID "
                                  f"command to {address}!")

            self.expecting_xid_response = True

        res = self.network_layer.exchange_identification(
            address, include_information, user_parameters, user_data,
            blocking)
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: XID sent")
        return res

    def flush(self):
        if self.network_layer:
            return self.network_layer.flush()

        res = self.serial_interface.flush()
        return res

    def get_data_link_status(self):
        """
        Query the data link status

        :return: one of the operational_modes
        """
        if not self.network_layer:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Not Open")
            return self.FAILED

        return self.network_layer.get_data_link_status()

    def get_test_response(self):
        if not self.si.enabled_option_12:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Test Command "
                                  f"not supported")
            return self.FAILED, -1, b""
        return self.network_layer.get_test_response()

    def open(self, blocking=False):
        self.blocking = blocking

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Opening, using "
                              f"{self.system_information}")

        if not self.dll or not self.dll.running.is_set():
            self.dll = data_link_layer.DataLinkLayer(self.serial_interface,
                self.do_stop, self.si, self.logger, self.record_filename)
            self.dll.start()
            while not self.dll.running.is_set() and not self.dll.error.is_set():
                time.sleep(0.01)
        self.dll.blocking = blocking

        if not self.network_layer or not self.network_layer.running.is_set():
            # start the network_layer
            self.network_layer = nl.NetworkLayer(self.dll, self.si,
                self.do_stop, self.logger, self.record_filename)
            self.network_layer.start()
            while (not self.do_stop.is_set() and
                   not self.network_layer.running.is_set()):
                time.sleep(0.01)

        if self.si.enabled_option_1:
            if not self.network_layer.exchange_identification_callback:
                self.set_exchange_identification_callback(
                    self.default_exchange_identification_callback)
            if not self.network_layer.exchange_identification_response_callback:
                self.set_exchange_identification_response_callback(
                    self.default_exchange_identification_response_callback)

        if (self.si.enabled_option_5 and
                self.si.station_role in [dsr.PRIMARY, dsr.PEER, dsr.COMBINED]
                and not self.network_layer.request_initialization_callback):
            self.set_request_initialization_callback(
                self.default_request_initialization_callback)

        if (self.si.enabled_option_6 and
                self.si.station_role in [dsr.SECONDARY, dsr.PEER, dsr.COMBINED]
                and not self.network_layer.poll_received_callback):
            self.set_poll_received_callback(
                self.default_poll_received_callback)

        if self.si.enabled_option_13 and not self.request_disconnect_callback:
            self.set_request_disconnect_callback(
                self.default_request_disconnect_received_callback)

        if self.si.enabled_option_18 and not self.data_link_disconnect_callback:
            self.set_data_link_disconnect_callback(
                self.default_data_link_disconnect_callback)

        if self.si.enabled_option_19 and not self.data_link_setup_callback:
            self.set_data_link_setup_callback(
                self.default_data_link_setup_callback)

        return

    def poll(self, destination, response_required=False, blocking=False):
        if not self.si.enabled_option_6:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Poll Command "
                                  f"not supported")
            return self.PROTOCOL_OPTION_ERROR

        if not self.network_layer:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Not Open")
            return self.FAILED

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Sending Test "
                              f"Command to {destination}!")

        res = self.network_layer.poll(destination, response_required, blocking)
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Poll sent")
        return res

    def read(self, blocking=False):
        """

        :return:
        """
        address, control, information = self.network_layer.read(blocking)

        if not address or not control:
            if self.logger and not self._already_logged:
                self.logger.debug(f"Client {self.si.address}: no messages")
            self._already_logged = True
            return None
        self._already_logged = False

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: read {information}")
        return information

    def ready(self):
        if self.si.station_role != dsr.PRIMARY:
            if self.logger:
                self.logger.error(
                    f"Client {self.si.address}: ready to receive not sent, "
                    f"station is not PRIMARY")
            return False

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: ready to receive")
        res = self.network_layer.ready()
        return res

    def recv(self, blocking=False):
        """

        :return:
        """
        address, control, information = self.network_layer.recv(blocking)

        if not address or not control:
            if self.logger and not self._already_logged:
                self.logger.debug(f"Client {self.si.address}: no messages")
            self._already_logged = True
            return None
        self._already_logged = False

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: recv {information}")
        return information

    def request_disconnect(self, blocking=False):
        """
        Sends the Request Disconnect response, requires Option 13

        :param blocking:
        :return: the number of bytes sent, or an error code
        """
        if not self.si.enabled_option_13:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Request "
                                  f"Disconnect not supported")
            return self.FAILED

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Sending RD "
                              f"response ...")

        res = self.network_layer.request_disconnect(blocking=blocking)
        return res

    def request_initialization(self, blocking=False):
        if not self.si.enabled_option_5:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: "
                    f"Request Initialization Command not supported")
            return self.PROTOCOL_OPTION_ERROR

        if not self.network_layer:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Not Open")
            return self.FAILED

        if self.si.station_role == dsr.PRIMARY:
            if logger:
                logger.error(f"Client {self.si.address}: "
                    f"Request Initialization Command not supported for PRIMARY")
            return self.PROTOCOL_OPTION_ERROR

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Sending "
                f"Request Initialization Command")

        res = self.network_layer.request_initialization()
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: "
                              f"Request Initialization Command sent")
        if res < 0:
            return res

        if blocking:
            while not self.do_stop.is_set():
                mode = self.get_data_link_status()
                if mode == self.FAILED:
                    # if we failed to read the mode, return failure
                    return mode
                elif mode == self.si.operational_mode:
                    # if we reached the desired operational mode, then done
                    return self.SUCCESS
                elif mode != operational_mode.IM:
                    # if we are in any other mode besides Initialization Mode
                    # return the mode
                    return mode
                time.sleep(0.001)

        return res

    def rim_response_callback(self, address, control, information):
        """
        Used by Option 5, a secondary/combined station is requesting
        initialization and will reset its state variables to zero.

        This class may need to record the change in destination state
        variables. Do that here now.
        """
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: "
                f"Received RIM response from {address} with control={control} "
                f"and information={information}")
        # keeping a record of RIM Responses
        self.initialization_requests.append(address)
        return

    def send(self, destination, msg, blocking=False):
        """
        Sends data using UI frames. These frames are not sequence
        numbered or retransmitted

        :param destination: address of the destination station
        :param msg: the byte array to send
        :param blocking:
        :return: length of the message, or -1 unknown
        """
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: send {msg}")

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.UI)
        res = self.network_layer.write(control, destination, msg, blocking)
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: send complete, "
                              f"return={res}")
        return res

    def set_data_link_disconnect_callback(self, callback):
        self.network_layer.data_link_disconnect_callback = callback

    def set_data_link_setup_callback(self, callback):
        self.network_layer.data_link_setup_callback = callback

    def set_exchange_identification_callback(self, callback):
        if self.si.enabled_option_1:
            self.network_layer.exchange_identification_callback = callback
        return

    def set_exchange_identification_response_callback(self, callback):
        if self.si.enabled_option_1:
            self.network_layer.exchange_identification_response_callback = callback
        return

    def set_poll_received_callback(self, callback):
        if (self.si.enabled_option_6 and
                self.si.station_role in [dsr.SECONDARY, dsr.PEER, dsr.COMBINED]):
            self.network_layer.poll_received_callback = callback
        return

    def set_request_disconnect_callback(self, callback):
        self.network_layer.request_disconnect_callback = callback

    def set_request_initialization_callback(self, callback):
        if (self.si.enabled_option_5 and
                self.si.station_role in [dsr.PRIMARY, dsr.PEER, dsr.COMBINED]):
            self.network_layer.request_initialization_callback = callback
        return

    def setup_data_link(self, destination, parameters=b"", message=b"",
                        blocking=False):
        """
        :return:
        """
        if self.logger:
            self.logger.info(
                f"Client {self.si.address}: setup data link ...")

        # if we were previously not RNR, we are now
        try:
            self.network_layer.receive_not_ready_list.remove(
                self.HDLC_NOT_READY)
        except ValueError:
            pass

        res = self.network_layer.setup_data_link(destination, message,
                                                 parameters, blocking=blocking)
        if res >= 0:
            self.remote_address = destination
        return res

    def stream(self, destination, msg):
        """
        Sends data using UIH frames. These frames are not sequence numbered
        or retransmitted. Only the header is CRC'd so bit errors may occur
        within the message body without causing a CRC failure.

        :param destination: address of the destination station
        :param msg: the byte array to send
        :return: length of the message, or -1 unknown
        """
        if not self.si.enabled_option_20:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: UIH stream "
                                  f"not supported")
            return self.dll.FAILED

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: stream {msg}")

        pf = 0

        control = ControlField(ControlField.U_FORMAT,
                               command_encodings.UIH, pf)
        res = self.network_layer.write(control, destination, msg)
        return res

    def test(self, destination, information=b"", pf=0, blocking=False):
        """

        :param destination:
        :param information:
        :param pf: 0 is command (poll), 1 is response (final)
        :return:
        """
        if not self.si.enabled_option_12:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Test Command "
                                  f"not supported")
            return self.PROTOCOL_OPTION_ERROR

        if not self.network_layer:
            if self.logger:
                self.logger.error(f"Client {self.si.address}: Not Open")
            return self.FAILED

        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Sending Test "
                              f"Command to {destination}!")

        res = self.network_layer.test(destination, information, pf)
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: Test sent")

        if blocking:
            while not self.do_stop.is_set():
                test_res = self.get_test_response()
                nlres, addr, msg = test_res
                if nlres == self.IN_PROGRESS:
                    time.sleep(0.001)
                    continue
                return test_res

        return res

    def testing_allow_next_incoming(self, in_msg=b""):
        if not self.network_layer:
            self.logger.error(f"TESTING {self.si.address}: requires network layer")
            return

        if self.logger:
            self.logger.debug(f"TESTING {self.si.address}: allow read next "
                              f"incoming: {in_msg.decode()}")

        self.network_layer.testing_allow_next_incoming()
        return

    def testing_allow_next_outgoing(self, addr=0, msg=b"", final=None):
        res = -1
        if not self.network_layer:
            self.logger.error(f"TESTING {self.si.address}: requires network layer")
            return res

        if self.logger:
            self.logger.debug(f"TESTING {self.si.address}: allow write next "
                              f"outgoing: {msg.decode()}")

        if addr:
            while self.network_layer.dll.busy_writing.is_set():
                time.sleep(0.001)
            res = self.write(addr, msg, final=final)

        self.network_layer.testing_allow_next_outgoing()
        return res

    def testing_initialize_variables(self):
        if not self.network_layer:
            self.logger.error(f"TESTING {self.si.address}: requires network layer")
            return

        if not self.network_layer:
            self.logger.error(f"TESTING {self.si.address}: initialize test "
                              f"variables")
            return

        self.network_layer.testing_initialize_variables()

        while not self.network_layer.test_blocked.is_set():
            time.sleep(0.01)

        return

    def write(self, destination, msg, blocking=False, final=None):
        """
        Writes I frames

        :param destination:
        :param msg:
        :param blocking: True returns after the message has been sent out
        the serial port, False returns as soon as the message is in the
        outgoing buffer. Default False
        :param final: True, False or None to force the P/F bit to 1 or 0,
        or per the algorithm. Default None
        :return:
        """
        if self.logger:
            blk_str = ""
            if blocking:
                blk_str = ", blocking"
            self.logger.debug(f"Client {self.si.address}: writing {msg}"
                              f"{blk_str}")
        control = ControlField(ControlField.I_FORMAT)
        if final:
            control.poll_bit = 1
        else:
            control.poll_bit = 0

        res = self.network_layer.write(control, destination, msg, blocking,
                                       final)
        if self.logger:
            self.logger.debug(f"Client {self.si.address}: write complete, "
                              f"return={res}")
        return res

    @staticmethod
    def _compare_options_lists(a_list, b_list):
        """
        Compare the two lists of options. Account for options that have
        multiple variations.

        :param a_list:
        :param b_list:
        :return: True, if they are acceptably the same
        """
        # first copy the lists, then remove all 3.x, 7, 10.x and 15.x
        al = copy.copy(a_list)
        bl = copy.copy(b_list)

        rej_list = ["3.1", "3.2", "3.3"]
        mod_list = ["10", "10.1", "10.2", "10.3"]
        trans_list = ["15", "15.1", "15.2", "15.3"]

        for xx in rej_list + ["7"] + mod_list + trans_list:
            if xx in al:
                al.remove(xx)
            if xx in bl:
                bl.remove(xx)

        # if the remaining values are not compatible, return False
        if al != bl:
            return False

        return True

    def _select_acceptance_information(self, remote_information):
        """
        This method attempts to implement 7.3.2.2 Specifying parameter
        values selected to generate an InformationField to send in an XID
        response frame.

        :param remote_information:
        :return:
        """
        cop = []
        copsrlist = remote_information.get_classes_of_procedures()
        # check this nodes Classes of Procedures against the remotes
        for copslcl in self.si.class_of_procedures:
            (designation, role, comms) = copslcl
            for copsr in copsrlist:
                designation_r = copsr.hdlc_class_name
                role_r = copsr.station_role
                comms_r = copsr.data_communication
                if designation in [class_designations.BAC,
                                   class_designations.BCC]:
                    if (designation == designation_r and role == role_r and
                            comms == comms_r):
                        tmp = ClassesOfProcedures(designation, role, comms)
                        cop.append(tmp)
                        break  # out of: for copsr in copsrlist
            if cop:
                # if agree upon ClassesOfProcedures, break
                break  # out of: for copslcl in self.si.class_of_procedures

        # check the Optional Functions against the remotes
        hofl = []
        hofrlist = remote_information.get_options()
        for hoflcl in self.si.options:
            # remove option 1 from hoflcl because it is not included in the
            # remote information
            try:
                idx = hoflcl.index("1")
                del hoflcl[idx]
            except ValueError:
                pass
            # sort the lists and compare them, accept the first match
            hoflcl = sorted(hoflcl)
            for hofr in hofrlist:
                hofr = sorted(hofr)
                if self._compare_options_lists(hofr, hoflcl):
                    hofl = hoflcl
                    break  # out of: for hofr in hofrlist
            if hofl:
                # if agree upon Optional Functions
                break  # out of: for hoflcl in self.si.options

        # 7.3.2.2 optional functions 3, 7, 10 and 15, one alternative must be
        # chosen. Prioritizing the following:
        # 3.1 > 3.2 > 3.3
        # 7.1 > 7
        # 10.3 > 10.2 > 10.1 > 10
        # 15 > 15.1 > 15.2 > 15.3
        all_rej_types = ["3.1", "3.2", "3.3"]
        all_mod_types = ["10.3", "10.2", "10.1", "10"]
        all_trans_types = ["15", "15.1", "15.2", "15.3"]
        for all_t in [all_rej_types, all_mod_types, all_trans_types]:
            # for each list, remove the unused values from hofl
            # they are listed in priority order, start with the first
            for entry in all_t:
                if entry in hofl:
                    # this entry is in the hof, remove the others
                    for rem in all_t:
                        if rem == entry:  # this is the one we want to keep
                            continue
                        if rem in hofl:
                            hofl.remove(rem)

        # 7.4 FCS negotiation is only performed in data link disconnected
        disconnected = False
        if self.get_data_link_status() == self.si.disconnected_mode:
            disconnected = True
            # 14.1 > 14 > 14.2
            fcs_list = ["14.1", "14", "14.2"]
            for fcs in fcs_list:
                if fcs in hofl:
                    for rem in fcs_list:
                        if rem == fcs:  # this is the FCS we want to keep
                            continue
                        if rem in hofl:
                            hofl.remove(rem)

        hof = [HdlcOptionalFunctions(hofl, disconnected)]

        # remote Hdlc Parameters
        hdlcpr = remote_information.get_hdlc_parameters()
        # 7.3.2.2 for the window size and max information field length,
        # use the minimum values
        info_len_rx = min(hdlcpr.max_information_field_len_rx,
                          self.si.maximum_information_field_len_rx)
        info_len_tx = min(hdlcpr.max_information_field_len_tx,
                          self.si.maximum_information_field_len_tx)
        win_size_rx = min(hdlcpr.window_size_rx, self.si.window_size_rx)
        win_size_tx = min(hdlcpr.window_size_tx, self.si.window_size_tx)

        hdlcp = HdlcParametersGroup(self.si, cop, hof,
            operational_mode=self.get_data_link_status())
        hdlcp.max_information_field_len_rx = info_len_rx
        hdlcp.max_information_field_len_tx = info_len_tx
        hdlcp.window_size_rx = win_size_rx
        hdlcp.window_size_tx = win_size_tx

        # 7.3.2.2 parameters not supported by the receiver are ignored
        hdlcp.ack_timer_ms = self.si.ack_timer_ms
        hdlcp.retransmission_attempts = self.si.retransmission_attempts
        hdlcp.reply_delay_ms = self.si.reply_delay_ms
        hdlcp.port_number = self.si.port_number
        hdlcp.number_of_protected_bits = self.si.number_of_protected_bits
        hdlcp.address_field_count = self.si.address_field_count
        hdlcp.intra_frame_timeout_ms = self.si.intra_frame_timeout_ms

        # 7.5 Negotiation of Frame Format
        hdlcp.supported_frame_format_types_list = []
        # - negotiation is performed only in the disconnected mode
        if self.get_data_link_status() == self.si.disconnected_mode:
            ffs_remote = hdlcpr.supported_frame_format_types_list
            ffs_lcl = self.si.supported_frame_format_types_list
            ffs_mutual = []
            for ff in ffs_remote:
                if ff in ffs_lcl:
                    ffs_mutual.append(ff)
            hdlcp.supported_frame_format_types_list = ffs_mutual

        return hdlcp

    pass
