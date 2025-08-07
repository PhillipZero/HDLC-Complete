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
import array


class AddressField:
    # 6.4 Addressing scheme
    # All commands shall be sent containing the destination data station
    # address and responses shall contain the assigned transmitting data
    # station address

    # 4.8 Addressing conventions
    # 4.8.2 All-station address
    # The all-stations address is only used with command frames
    ALL_STATION = b'\xff'
    ALL_STATION_INT = int.from_bytes(ALL_STATION, "big")

    # 4.8.3 No-station address
    NO_STATION = b'\x00'
    NO_STATION_INT = int.from_bytes(NO_STATION, "big")

    def __init__(self, options):
        self.options = options
        return

    @classmethod
    def pack(cls, address, option_7):
        if option_7 and address != AddressField.ALL_STATION_INT:
            # Note: subsequent readings of the standard make me think the bit
            # ordering is reversed here...
            # provides for greater than single octet addressing
            # determine number of octets in the address
            octets = [address & 0x7f]
            shifted_address = address >> 7
            while shifted_address > 0:
                octets.append(shifted_address & 0x7f)
                shifted_address = shifted_address >> 7
            octets.reverse()
            octets[-1] = octets[-1] | 0x80  # set the LSB on the last octet
            address_bytes = array.array("B", octets).tobytes()
        else:
            address_bytes = address.to_bytes(1, "big")

        return address_bytes

    @classmethod
    def unpack(cls, frame_bytes, option_7):
        if len(frame_bytes) < 1:
            return 0, 0
        address_int = frame_bytes[0]
        address_len = 1
        address = address_int
        # 4.7.1 Extended address field
        if option_7:
            # Note: subsequent readings of the standard make me think the bit
            # ordering is reversed here
            top_bit = address_int & 0x80
            address = address & 0x7f
            while top_bit == 0:
                address_int = frame_bytes[address_len]
                address_len += 1
                address = address << 7 | address_int & 0x7f
                top_bit = address_int & 0x80
        return address_len, address
