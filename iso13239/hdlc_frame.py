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
import sys

import crccheck

from iso13239 import command_encodings
from iso13239.address_field import AddressField
from iso13239.control_field import ControlField
from iso13239.frame_format import FrameFormat


class HdlcFrame(object):

    FLAG = b'\x7e'
    FLAG_INT = int.from_bytes(FLAG, "big")

    CONTROL_OCTET = b'\x7d'
    CONTROL_OCTET_INT = int.from_bytes(CONTROL_OCTET, "big")

    SIXTH_BIT = b'\x20'
    SIXTH_BIT_INT = int.from_bytes(SIXTH_BIT, "big")

    # transparency for the DC1/XON and DC3/XOFF characters
    FLOW_CONTROL_TRANSPARENCY = [b'\x11', b'\x91', b'\x13', b'\x93']
    FLOW_CONTROL_TRANSPARENCY_INT = [int.from_bytes(xx, "big") for xx in FLOW_CONTROL_TRANSPARENCY]

    CONTROL_CHARACTER_TRANSPARENCY = [b'\x7f', b'\xff']
    CONTROL_CHARACTER_TRANSPARENCY_INT = [int.from_bytes(xx, "big") for xx in CONTROL_CHARACTER_TRANSPARENCY]

    CONTROL_CHARACTER_MASK = b'\x60'
    CONTROL_CHARACTER_MASK_INT = int.from_bytes(CONTROL_CHARACTER_MASK, "big")

    MINIMUM_MSG_LENGTH = 4  # 1 address, 1 control, 2 FCS-16

    def __init__(self, system_information, logger):
        """

        :param options:
        :type class_and_options.ClassAndOptions:
        :param logger:
        """
        self.logger = logger
        self.si = system_information
        self.crc8_func = None
        if self.si.enabled_option_14_1:
            HdlcFrame.MINIMUM_MSG_LENGTH = 6  # 1 address, 1 control, 4 FCS-32
        if self.si.enabled_option_14_2:
            self.crc8_func = crccheck.crc.Crc(8, 0x07, 0xff, True, True, 0xff)
            HdlcFrame.MINIMUM_MSG_LENGTH = 3  # 1 address, 1 control, 1 FCS-8
        return

    def build_frame(self, address, control, information=b"",
                    force_fcs_16=False, frame_format=FrameFormat.BASIC):
        """

        :param address:
        :param control:
        :param information:
        :param force_fcs_16: used by XID negotiation
        :param frame_format:
        :return: bytes
        """
        frames = []

        # generate one or more frames, loop ends when there is no more
        # information data
        while True:

            # Multiple address fields
            if self.si.enabled_option_21 and isinstance(address, type([])):
                if self.logger:
                    self.logger.debug(f"HdlcFrame {self.si.address}: building frame with "
                        f"{self.si.address_field_count} addresses")
                # Option 21 - multiple address fields
                # provides the ability to have more than one address field in a
                # consecutive manner following the opening flag
                address_bytes = bytearray()
                max_addr = min(len(address), self.si.address_field_count)
                for addr in address[:max_addr]:
                    address_bytes += AddressField.pack(addr,
                                                       self.si.enabled_option_7)
                if max_addr < self.si.address_field_count:
                    # terminate addresses with NO_STATION
                    address_bytes += AddressField.NO_STATION
            else:
                # single address field
                address_bytes = AddressField.pack(address,
                                                  self.si.enabled_option_7)

            if self.logger:
                self.logger.debug(f"HdlcFrame {self.si.address}: address_bytes="
                                  f"{binascii.hexlify(address_bytes)}")

            # Provides the frame format field immediately following the
            # opening flag sequence. XID parameter contains a bit mask of the
            # frame format types supported by this station.
            header = address_bytes + control.to_bytes()

            # Determine the length of the frame.
            # Total Length = Frame Format Length + Header + Optional HCS +
            #     Information + FCS
            total_length = len(header) + len(information)
            if force_fcs_16:
                total_length += 2
                fcs_len = 2
            else:
                # add the length of the FCS
                if self.si.enabled_option_14_2:
                    total_length += 1  # 8-bit FCS
                    fcs_len = 1
                elif self.si.enabled_option_14:
                    total_length += 2  # 16-bit FCS
                    fcs_len = 2
                elif self.si.enabled_option_14_1:
                    total_length += 4  # 32-bit FCS
                    fcs_len = 4
                else:
                    total_length += 2  # default FCS is a 16-bit FCS
                    fcs_len = 2

            # If the frame has an HCS
            hcs_len = 0
            if (self.si.enabled_option_26 and information and
                    frame_format in [2, 3]):
                # The HCS can only be used with Option 22. The HCS is the same
                # length as the FCS and uses the same polynomial. Frames that do
                # not contain an information field do not contain an HCS and an
                # FCS, only an FCS (Annex H.3)
                if force_fcs_16:
                    total_length += 2
                    hcs_len = 2
                else:
                    if self.si.enabled_option_14_2:
                        total_length += 1  # 8-bit FCS
                        hcs_len = 1
                    elif self.si.enabled_option_14:
                        total_length += 2  # 16-bit FCS
                        hcs_len = 2
                    elif self.si.enabled_option_14_1:
                        total_length += 4  # 32-bit FCS
                        hcs_len = 4
                    else:
                        total_length += 2  # 16-bit FCS
                        hcs_len = 2

            ffobj = FrameFormat(frame_format, total_length,
                                self.si.enabled_option_23)
            fmt_header = ffobj.to_bytes() + header

            if ffobj.message_segment:
                info_len = (ffobj.message_length - len(fmt_header) - hcs_len
                            - fcs_len)
            else:
                info_len = len(information)

            if self.logger and frame_format >= 0:
                self.logger.debug(f"HdlcFrame {self.si.address}: frame_format={frame_format}, "
                    f"ffobj.message_length={ffobj.message_length}, "
                    f"len(fmt_header)={len(fmt_header)}, hcs_len={hcs_len}, "
                    f"fcs_len={fcs_len}, info_len={info_len}")

            hcs_bytes = bytearray()
            if (self.si.enabled_option_26 and information and
                    frame_format in [2, 3]):
                if self.logger:
                    self.logger.debug(f"HdlcFrame {self.si.address}: adding HCS")
                # HCS can only be used with Option 22. It is the same size and
                # polynomial as the FCS. Frames that do not have an information
                # field do not contain an HCS
                if force_fcs_16:
                    hcs = crccheck.crc.Crc16IsoHdlc().calc(fmt_header)
                    hcs_bytes = hcs.to_bytes(2, "big")
                else:
                    if self.si.enabled_option_14_2:
                        crc8_func = crccheck.crc.Crc(8, 0x07, 0xff, True, True,
                                                     0xff)
                        hcs = crc8_func.calc(fmt_header)
                        hcs_bytes = hcs.to_bytes(1, "big")
                    elif self.si.enabled_option_14:
                        hcs = crccheck.crc.Crc16IsoHdlc().calc(fmt_header)
                        hcs_bytes = hcs.to_bytes(2, "big")
                    elif self.si.enabled_option_14_1:
                        hcs = crccheck.crc.Crc32IsoHdlc().calc(fmt_header)
                        hcs_bytes = hcs.to_bytes(4, "big")
                    else:
                        hcs = crccheck.crc.Crc16IsoHdlc().calc(fmt_header)
                        hcs_bytes = hcs.to_bytes(2, "big")

            frame = fmt_header + hcs_bytes + information[:info_len]
            remaining_information = information[info_len:]

            frames.append(frame)
            information = remaining_information
            if not information:
                break

        # for each frame, add the FCS
        for ii in range(len(frames)):
            frame = frames[ii]

            # Option 20: UIH, the FCS is calculated over the first N bits
            if (control.modifier == command_encodings.UIH and
                    self.si.enabled_option_20):
                # Option 20: UIH requires a variable to define the number of bits
                # protected by the FCS.
                bytes_protected = self.si.number_of_protected_bits // 8
                bits_protected_remaining = self.si.number_of_protected_bits % 8
            else:
                # No Option 20, therefore the FCS covers the entire frame
                bytes_protected = len(frame)
                bits_protected_remaining = 0

            protected_frame = frame[:bytes_protected]
            if bits_protected_remaining and len(frame) > bytes_protected:
                tmp = frame[bytes_protected]
                # create a mask to zero out unprotected bits, a byte is sent
                # LSB first, so protected bits start with the LSB
                mask = 0x00
                for _ in range(bits_protected_remaining):
                    mask = (mask << 1) | 0x01
                protected_frame += (tmp & mask).to_bytes(1, "big")

            if force_fcs_16:
                fcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
                fcs_bytes = fcs.to_bytes(2, "big")
                if self.logger:
                    bits_str = ""
                    if bits_protected_remaining:
                        bits_str = f", {bits_protected_remaining} bits"
                    self.logger.debug(f"HdlcFrame {self.si.address}: build_frame 16-bit "
                        f"FCS={binascii.hexlify(fcs_bytes)} covering "
                        f"{bytes_protected} bytes{bits_str}")
            else:
                if self.si.enabled_option_14_2:
                    fcs = self.crc8_func.calc(protected_frame)
                    fcs_bytes = fcs.to_bytes(1, "big")
                    if self.logger:
                        self.logger.debug(f"HdlcFrame {self.si.address}: build_frame 8-bit "
                                          f"FCS={binascii.hexlify(fcs_bytes)}")
                elif self.si.enabled_option_14:
                    fcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
                    fcs_bytes = fcs.to_bytes(2, "big")
                    if self.logger:
                        bits_str = ""
                        if bits_protected_remaining:
                            bits_str = f", {bits_protected_remaining} bits"
                        self.logger.debug(
                            f"HdlcFrame {self.si.address}: build_frame 16-bit "
                            f"FCS={binascii.hexlify(fcs_bytes)} covering "
                            f"{bytes_protected} bytes{bits_str}")
                elif self.si.enabled_option_14_1:
                    fcs = crccheck.crc.Crc32IsoHdlc().calc(protected_frame)
                    fcs_bytes = fcs.to_bytes(4, "big")
                    if self.logger:
                        self.logger.debug(f"HdlcFrame {self.si.address}: build_frame 32-bit "
                                          f"FCS={binascii.hexlify(fcs_bytes)}")
                else:
                    fcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
                    fcs_bytes = fcs.to_bytes(2, "big")
                    if self.logger:
                        bits_str = ""
                        if bits_protected_remaining:
                            bits_str = f", {bits_protected_remaining} bits"
                        self.logger.debug(
                            f"HdlcFrame {self.si.address}: build_frame 16-bit "
                            f"FCS={binascii.hexlify(fcs_bytes)} covering "
                            f"{bytes_protected} bytes{bits_str}")

            frame = frame + fcs_bytes
            frames[ii] = frame

        if self.logger:
            self.logger.debug(f"HdlcFrame {self.si.address}: build_frame returned:")
            for fr in frames:
                self.logger.debug(f"  {binascii.hexlify(fr)}")
        return frames

    def check_frame(self, frame_format, frame):
        if self.logger:
            self.logger.debug(f"HdlcFrame {self.si.address}: check_frame called: "
                              f"{binascii.hexlify(frame)}")
        error_return = ([], ControlField(), bytes())

        # if there is a frame_format, verify it matches the message and the
        # message length
        if frame_format >= 0:
            rcvd_ff = FrameFormat(using_segmentation=self.si.enabled_option_23)
            if not rcvd_ff.from_bytes(frame):
                if self.logger:
                    self.logger.debug(f"HdlcFrame {self.si.address}: check_frame failed to parse "
                                      f"FrameFormat header")
                return error_return
            if rcvd_ff.format != frame_format:
                # if self.logger:
                #     self.logger.debug(f"HdlcFrame {self.si.address}: check_frame frame format "
                #                       f"mismatch")
                return error_return
            if rcvd_ff.message_length != len(frame):
                if self.logger:
                    self.logger.debug(f"HdlcFrame {self.si.address}: check_frame incorrect "
                                      f"message length {rcvd_ff.message_length} "
                                      f"vs {len(frame)}")
                return error_return

        address_start = 0
        if self.si.enabled_option_22:
            if frame_format == 0:
                address_start = 1
            elif 0 < frame_format < 8:
                address_start = 2
            elif frame_format == 8:
                address_start = 3

        address = []
        address_end = address_start
        address_count = 1
        if self.si.enabled_option_21:
            if self.logger:
                self.logger.debug(f"HdlcFrame {self.si.address}: checking for "
                    f"{self.si.address_field_count} addresses")
            # Multiple address fields
            address_count = self.si.address_field_count

        for _ in range(address_count):
            addr_len, addr = AddressField.unpack(frame[address_start:],
                                                 self.si.enabled_option_7)
            address_end += addr_len
            address_start += addr_len
            if addr == AddressField.NO_STATION_INT:
                break
            address.append(addr)

        if self.logger:
            self.logger.debug(f"HdlcFrame {self.si.address}: addresses are={address}")

        control_len = 1
        cf_format = ControlField.control_field_format(frame[address_end])
        if cf_format in [ControlField.I_FORMAT, ControlField.S_FORMAT]:
            if self.si.enabled_option_10_1:
                control_len = 2
            elif self.si.enabled_option_10_2:
                control_len = 4
            elif self.si.enabled_option_10_3:
                control_len = 8
        control_end = address_end+control_len
        control = ControlField.from_bytes(frame[address_end:control_end])

        hcs_len = 0
        fcs8_len = 1
        fcs16_len = 2
        fcs32_len = 4

        # Check HCS inserted after control field
        if (self.si.enabled_option_26 and self.si.enabled_option_22 and
                frame_format in [2, 3]):
            # HCS can only be used with Option 22. It is the same size and
            # polynomial as the FCS. Frames that do not have an information
            # field do not contain an HCS
            protected_frame = frame[:control_end]
            res = True
            hcs_rx = b"error"
            hcs_calc = b"error"
            for hcs_len in [fcs32_len, fcs16_len, fcs8_len]:
                # check this FCS type if it is enabled
                if ((hcs_len == fcs32_len and self.si.enabled_option_14_1) or
                        (hcs_len == fcs16_len and self.si.enabled_option_14) or
                        (hcs_len == fcs8_len and self.si.enabled_option_14_2)):
                    if hcs_len == fcs8_len and self.si.enabled_option_14_2:
                        hcs = self.crc8_func.calc(protected_frame)
                    elif hcs_len == fcs32_len and self.si.enabled_option_14_1:
                        hcs = crccheck.crc.Crc32IsoHdlc().calc(protected_frame)
                    elif hcs_len == fcs16_len:
                        hcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
                    else:
                        continue

                    hcs_calc = hcs.to_bytes(hcs_len, "big")
                    hcs_rx = frame[control_end:control_end + hcs_len]
                    if hcs_rx != hcs_calc:
                        res = False
                    else:
                        res = True
                        break  # out of: for hcs_len in [fcs...]
                else:
                    # this FCS is not enabled, try the next one
                    continue
                if not res:
                    # if FCS-32 failed, try FCS-16 if it is enabled
                    if hcs_len == fcs32_len and self.si.enabled_option_14:
                        continue
                break  # out of: for hcs_len in [fcs...]
            if not res:
                # if none of the HCS's worked, return the failure
                if self.logger:
                    self.logger.debug(f"HdlcFrame {self.si.address}: "
                        f"HCS check failed, rx={binascii.hexlify(hcs_rx)}, "
                        f"calculated={binascii.hexlify(hcs_calc)}, dropping "
                        f"{binascii.hexlify(frame)}")
                return error_return
            elif self.logger:
                self.logger.debug(f"HdlcFrame {self.si.address}: "
                    f"HCS check passed, rx={binascii.hexlify(hcs_rx)}, "
                    f"calculated={binascii.hexlify(hcs_calc)}")

        # 7.4 during FCS negotiation, if the station supports fcs-16 and
        # fcs-32, it tries them both until a selection has been made
        res = True
        for fcs_len in [fcs32_len, fcs16_len, fcs8_len]:
            if fcs_len == fcs32_len:
                fcs_len_str = "32-bit FCS"
            elif fcs_len == fcs16_len:
                fcs_len_str = "16-bit FCS"
            else:
                fcs_len_str = "8-bit FCS"
            # check this FCS type if it is enabled
            if ((fcs_len == fcs32_len and self.si.enabled_option_14_1) or
                    (fcs_len == fcs16_len and self.si.enabled_option_14) or
                    (fcs_len == fcs8_len and self.si.enabled_option_14_2)):
                res = self._check_fcs(control, fcs_len, frame)
            else:
                # this FCS is not enabled, try the next one
                continue
            if not res:
                # if FCS-32 failed, try FCS-16 if it is enabled
                if fcs_len == fcs32_len and self.si.enabled_option_14:
                    continue
            break
        if not res:
            # if none of the FCS's worked, return the failure
            if self.logger:
                self.logger.debug(f"HdlcFrame {self.si.address}: {fcs_len_str} "
                    f"failed, dropping {binascii.hexlify(frame)}")
            return error_return

        information = frame[control_end + hcs_len:-fcs_len]

        return address, control, information

    def _check_fcs(self, control, fcs_len, frame):
        # Option 20: UIH, the FCS is calculated over the first N bits
        if (control.modifier == command_encodings.UIH and
                self.si.enabled_option_20):
            # Option 20: UIH requires a variable to define the number of bits
            # protected by the HCS.
            bytes_protected = self.si.number_of_protected_bits // 8
            bits_protected_remaining = self.si.number_of_protected_bits % 8
        else:
            bytes_protected = len(frame) - fcs_len
            bits_protected_remaining = 0

        protected_frame = frame[:bytes_protected]
        if bits_protected_remaining:
            # if there are some bits protected in the next byte, mask off the
            # unprotected bits and zero fill for the FCS calculation
            tmp = frame[bytes_protected]
            mask = 0x00
            # keep bits protects LSBs
            for ii in range(bits_protected_remaining):
                mask = (mask << 1) | 0x01
            protected_frame += (tmp & mask).to_bytes(1, "big")

        if self.si.enabled_option_14_2 and fcs_len == 1:
            fcs = self.crc8_func.calc(protected_frame)
            fcs_calc = fcs.to_bytes(1, "big")
        elif self.si.enabled_option_14 and fcs_len == 2:
            fcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
            fcs_calc = fcs.to_bytes(2, "big")
        elif self.si.enabled_option_14_1 and fcs_len == 4:
            fcs = crccheck.crc.Crc32IsoHdlc().calc(protected_frame)
            fcs_calc = fcs.to_bytes(4, "big")
        else:
            fcs = crccheck.crc.Crc16IsoHdlc().calc(protected_frame)
            fcs_calc = fcs.to_bytes(2, "big")

        fcs_rx = frame[-fcs_len:]

        fcs8_len = 1
        fcs16_len = 2
        fcs32_len = 4
        if fcs_len == fcs32_len:
            fcs_len_str = "32-bit FCS"
        elif fcs_len == fcs16_len:
            fcs_len_str = "16-bit FCS"
        else:
            fcs_len_str = "8-bit FCS"

        if fcs_rx != fcs_calc:
            if self.logger:
                self.logger.error(f"HdlcFrame {self.si.address}: "
                                  f"FCS check failed, {fcs_len_str} "
                                  f"rx={binascii.hexlify(fcs_rx)}")
            # if self.logger:
            #     self.logger.debug(f"FCS check failed, {fcs_len_str} "
            #                       f"rx={binascii.hexlify(fcs_rx)}, "
            #                       f"calculated={binascii.hexlify(fcs_calc)}")
            # print(f"{fcs_len_str} failed, dropping {binascii.hexlify(frame)}",
            #       file=sys.stderr)
            return False
        if self.logger:
            bits_str = ""
            if bits_protected_remaining:
                bits_str = f", {bits_protected_remaining} bits"
            self.logger.debug(
                f"HdlcFrame {self.si.address}: FCS check passed, {fcs_len_str}"
                f" FCS={binascii.hexlify(fcs_calc)} covering "
                f"{bytes_protected} bytes{bits_str}")

        return True

    pass  # End of class HdlcFrame
