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
from iso13239 import command_encodings
from iso13239 import supervisory_encodings


class ControlField(object):

    # Format values
    E_FORMAT = 0  # Error

    I_FORMAT = 1  # INFORMATION_TRANSFER
    # 5.3.2 The I format is used to perform an information transfer. The
    # functions of N(S), N(R) adn P/F are independent; ie.e., each I frame
    # shall have an N(S) sequence number, an N(R) sequence number which may
    # or may not acknowledge additional I frams at the receiving data
    # station, and a P/F bit that may be set to 1 or 0

    S_FORMAT = 2  # SUPERVISORY
    # 5.3.3 The S format is used to perform data link supervisory control
    # functions such as acknowledging I frames, requesting retransmission of
    # I frames, and requesting a temporary suspension of transmission of I
    # frames. The functions of N(R) and P/F are independent; i.e., each S
    # format frame shall have an N(R) sequence number which may or may not
    # acknowledge additional I frames at the receiving data station,
    # and a P/F bit that may be set to 1 or 0

    U_FORMAT = 3  # UNNUMBERED
    # 5.3.4 The U format is used to provide additional data link control
    # functions and unnumbered information transfer. This format shall
    # contain no sequence numbers, but shall include a P/F bit that may be
    # set to 1 or 0. Five modifier bit positions are available, this allowing
    # definition of up to 32 additional command functions and 32 additional
    # response functions

    # Default poll/final bit value
    PF_UNDEFINED = -1

    # Module size values
    MODULO_8 = 8
    MODULO_128 = 128
    MODULO_32768 = 32768
    MODULO_2147483648 = 2147483648

    # Default module size is modulo 8
    modulo_size = MODULO_8

    # number of octets in the sequence number. Can be changed to 2 through
    # the SXXME command, or to 4 or 8 using the SM command during data
    # link setup
    sequence_number_length_octets = 1

    def __init__(self, control_format=E_FORMAT, modifier=0, poll_bit=PF_UNDEFINED,
                 send_sequence_number=0, receive_sequence_number=0,
                 supervisor_function=0):
        self.format = control_format
        self.modifier = modifier
        self.poll_bit = poll_bit
        self.send_sequence_number = send_sequence_number
        self.receive_sequence_number = receive_sequence_number
        self.supervisor_function = supervisor_function

        # set the poll bit to a 1 or 0, not True/False
        if self.poll_bit:
            self.poll_bit = 1
        else:
            self.poll_bit = 0

        if ControlField.sequence_number_length_octets == 2:
            # mod 128, two bytes
            ControlField.modulo_size = self.MODULO_128
        elif ControlField.sequence_number_length_octets == 4:
            # mod 32,768, four bytes
            ControlField.modulo_size = self.MODULO_32768
        elif ControlField.sequence_number_length_octets == 8:
            # mod 2,147,483,648, eight bytes
            ControlField.modulo_size = self.MODULO_2147483648
        else:
            # mod 8, one byte
            ControlField.modulo_size = self.MODULO_8

        assert self.format in [self.E_FORMAT, self.I_FORMAT, self.S_FORMAT,
                               self.U_FORMAT], \
            f"Unknown format: {self.format}"

        return

    def to_string(self, is_response=False):
        if self.poll_bit == 1:
            pf_str = "1"
        elif self.poll_bit == 0:
            pf_str = "0"
        else:
            pf_str = "UNDEFINED"
            self.poll_bit = ControlField.PF_UNDEFINED

        if self.format == self.E_FORMAT:
            res = "E_FORMAT"
        elif self.format == self.I_FORMAT:
            res = (f"I_FORMAT("
                   f"n(s)={self.send_sequence_number}, "
                   f"n(r)={self.receive_sequence_number}, pf={pf_str})")
        elif self.format == self.U_FORMAT:
            res = (f"U_FORMAT("
                   f"{command_encodings.to_string(self.modifier, is_response)}, "
                   f"pf={pf_str})")
        elif self.format == self.S_FORMAT:
            res = (f"S_FORMAT("
                f"{supervisory_encodings.to_string(self.supervisor_function)}, "
                f"n(r)={self.receive_sequence_number}, "
                f"pf={pf_str})")
        else:
            res = "Error"

        return res

    def sstr(self, is_response=False, include_pf=False):
        if self.format == self.E_FORMAT:
            res = "ERR"
        elif self.format == self.I_FORMAT:
            if self.poll_bit == 1:
                if is_response:
                    pf_str = "F"
                else:
                    pf_str = "P"
            elif self.poll_bit == 0:
                pf_str = ""
            else:
                pf_str = "UNDEFINED"
            res = (f"I{self.send_sequence_number},"
                   f"{self.receive_sequence_number}{pf_str}")
        elif self.format == self.U_FORMAT:
            res = f"{command_encodings.to_string(self.modifier, is_response)}"
            if include_pf:
                if self.poll_bit == 1:
                    if is_response:
                        pf_str = ",F"
                    else:
                        pf_str = ",P"
                elif self.poll_bit == 0:
                    pf_str = ""
                else:
                    pf_str = ",UNDEFINED"
                res = f"{res}{pf_str}"
        elif self.format == self.S_FORMAT:
            if self.poll_bit == 1:
                if is_response:
                    pf_str = ",F"
                else:
                    pf_str = ",P"
            elif self.poll_bit == 0:
                pf_str = ""
            else:
                pf_str = ",UNDEFINED"
            res = (f"{supervisory_encodings.to_string(self.supervisor_function)}"
                   f"{self.receive_sequence_number}{pf_str}")
        else:
            res = "Error"

        return res

    @staticmethod
    def control_field_format(b1):
        if b1 & 0x01 == 0:
            return ControlField.I_FORMAT
        elif b1 & 0x03 == 1:
            return ControlField.S_FORMAT
        elif b1 & 0x03 == 3:
            return ControlField.U_FORMAT
        return ControlField.E_FORMAT

    @staticmethod
    def from_bytes(byte_array):
        cb = byte_array[0]

        if cb & 0x01 == 0:
            con = ControlField(ControlField.I_FORMAT)
        elif cb & 0x03 == 0x01:
            con = ControlField(ControlField.S_FORMAT)
        elif cb & 0x03 == 0x03:
            # U format is:
            # Bits 8  7  6  5  4  3  2  1
            #      M  M  M  P  M  M  1  1
            con = ControlField(ControlField.U_FORMAT)
            # shift the P bit down to bit 1
            con.poll_bit = (cb >> 4) & 0x01
            # shift bits 8-7-6 down to 5-4-3, shift bits 4-3 down to 2-1
            con.modifier = ((cb >> 3) & 0x1c) | ((cb >> 2) & 0x03)
            # done, the control field is always 1 byte, do not continue parsing
            return con
        else:
            raise AssertionError("This should not be possible")

        # parse the sequence numbers
        if ControlField.sequence_number_length_octets == 2:
            # mod 128, two bytes
            ns = (byte_array[0] >> 1) & 0x7f
            nr = (byte_array[1] >> 1) & 0x7f
            pf = byte_array[1] & 0x01
        elif ControlField.sequence_number_length_octets == 4:
            # mod 32,768, four bytes
            ns = (byte_array[0] >> 1) | (byte_array[1] << 7)
            pf = byte_array[2] & 0x01
            nr = (byte_array[2] >> 1) | (byte_array[3] << 7)
        elif ControlField.sequence_number_length_octets == 8:
            # mod 2,147,483,648, eight bytes
            ns = ((byte_array[0] >> 1) | (byte_array[1] << 7) |
                  (byte_array[2] << 15) | (byte_array[3] << 23))
            pf = byte_array[4] & 0x01
            nr = ((byte_array[4] >> 1) | (byte_array[5] << 7) |
                  (byte_array[6] << 15) | (byte_array[7] << 23))
        else:
            # mod 8, one byte
            # nrs = int.from_bytes(byte_array[0], "big")
            nrs = byte_array[0]
            nr = (nrs >> 5) & 0x07
            pf = (nrs >> 4) & 0x01
            ns = (nrs >> 1) & 0x07

        con.receive_sequence_number = nr
        con.poll_bit = pf
        if con.format == ControlField.S_FORMAT:
            # send_sequence_number is 0 because it is not used in S frames
            con.send_sequence_number = 0
            sup = (cb >> 2) & 0x03
            con.supervisor_function = sup
        else:
            con.send_sequence_number = ns

        return con

    def to_bytes(self):

        n_s = self.send_sequence_number
        n_r = self.receive_sequence_number

        pfb = self.poll_bit

        res = bytearray()

        if self.format == self.I_FORMAT:
            if ControlField.sequence_number_length_octets == 2:
                # mod 128, two bytes
                b0 = (n_s % 128) << 1
                b1 = (pfb & 0x01) | (n_r % 128) << 1
                res = b0.to_bytes(1, byteorder="big") + b1.to_bytes(1,
                                                                    byteorder="big")
            elif ControlField.sequence_number_length_octets == 4:
                # mod 32,768, four bytes
                b0 = ((n_s % 32768) << 1) & 0x00ff
                b1 = ((n_s % 32768) >> 7) & 0x00ff
                b2 = ((pfb & 0x01) | (n_r % 32768) << 1) & 0x00ff
                b3 = ((n_r % 32768) >> 7) & 0x00ff
                res = (b0.to_bytes(1, byteorder="big") +
                       b1.to_bytes(1, byteorder="big") +
                       b2.to_bytes(1, byteorder="big") +
                       b3.to_bytes(1, byteorder="big"))
            elif ControlField.sequence_number_length_octets == 8:
                # mod 2,147,483,648, eight bytes
                b0 = ((n_s % 2147483648) << 1) & 0x00ff
                b1 = ((n_s % 2147483648) >> 7) & 0x00ff
                b2 = ((n_s % 2147483648) >> 15) & 0x00ff
                b3 = ((n_s % 2147483648) >> 23) & 0x00ff
                b4 = ((pfb & 0x01) | (n_r % 2147483648) << 1) & 0x00ff
                b5 = ((n_r % 2147483648) >> 7) & 0x00ff
                b6 = ((n_r % 2147483648) >> 15) & 0x00ff
                b7 = ((n_r % 2147483648) >> 23) & 0x00ff
                res = (b0.to_bytes(1, byteorder="big") +
                       b1.to_bytes(1, byteorder="big") +
                       b2.to_bytes(1, byteorder="big") +
                       b3.to_bytes(1, byteorder="big") +
                       b4.to_bytes(1, byteorder="big") +
                       b5.to_bytes(1, byteorder="big") +
                       b6.to_bytes(1, byteorder="big") +
                       b7.to_bytes(1, byteorder="big"))
            else:
                # mod 8, one byte
                cc = 0 | (n_s % 8) << 1 | pfb << 4 | \
                     (n_r % 8) << 5
                res = cc.to_bytes(1, "big")
        elif self.format == self.S_FORMAT:
            if ControlField.sequence_number_length_octets == 2:
                # mod 128, two bytes
                b0 = 1 | (self.supervisor_function % 4) << 2
                b1 = (pfb & 0x01) | (n_r % 128) << 1
                res = b0.to_bytes(1, byteorder="big") + b1.to_bytes(1,
                                                                    byteorder="big")
            elif ControlField.sequence_number_length_octets == 4:
                # mod 32,768, four bytes
                b0 = 1 | (self.supervisor_function % 4) << 2
                b1 = 0
                b2 = ((pfb & 0x01) | (n_r % 32768) << 1) & 0x00ff
                b3 = ((n_r % 32768) >> 7) & 0x00ff
                res = (b0.to_bytes(1, byteorder="big") +
                       b1.to_bytes(1, byteorder="big") +
                       b2.to_bytes(1, byteorder="big") +
                       b3.to_bytes(1, byteorder="big"))
            elif ControlField.sequence_number_length_octets == 8:
                # mod 2,147,483,648, eight bytes
                b0 = 1 | (self.supervisor_function % 4) << 2
                b1 = 0
                b2 = 0
                b3 = 0
                b4 = ((pfb & 0x01) | (n_r % 2147483648) << 1) & 0x00ff
                b5 = ((n_r % 2147483648) >> 7) & 0x00ff
                b6 = ((n_r % 2147483648) >> 15) & 0x00ff
                b7 = ((n_r % 2147483648) >> 23) & 0x00ff
                res = (b0.to_bytes(1, byteorder="big") +
                       b1.to_bytes(1, byteorder="big") +
                       b2.to_bytes(1, byteorder="big") +
                       b3.to_bytes(1, byteorder="big") +
                       b4.to_bytes(1, byteorder="big") +
                       b5.to_bytes(1, byteorder="big") +
                       b6.to_bytes(1, byteorder="big") +
                       b7.to_bytes(1, byteorder="big"))
            else:
                # mod 8, one byte
                cc = 1 | (self.supervisor_function % 4) << 2 | pfb << 4 | \
                     (n_r % 8) << 5
                res = cc.to_bytes(1, "big")
        elif self.format == self.U_FORMAT:
            modifier_low = self.modifier % 4
            modifier_high = (self.modifier << 3) & 0xe0
            cc = 3 | modifier_low << 2 | pfb << 4 | modifier_high
            res = cc.to_bytes(1, "big")

        return res

    pass
