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


# 5.5.3.3 Unnumbered command encodings from Figure 15
SNRM = 0x10
SARM = 0x03  # same as DM response encoding
SABM = 0x07
DISC = 0x08  # same as RD response encoding
SNRME = 0x1b
SARME = 0x0b
SABME = 0x0f
SIM = 0x01  # same as RIM response encoding
UP = 0x04
UI = 0x00  # same as response encoding
XID = 0x17  # same as response encoding
RSET = 0x13
TEST = 0x1c  # same as response encoding
SM = 0x18
UIH = 0x1f  # same as response encoding

COMMAND_ONLY = [SNRM, SABM, SNRME, SARME, SABME, UP, RSET, SM]

# 5.5.3.4 Unnumbered responses from Figure 17
UA = 0x0c
FRMR = 0x11
DM = 0x03  # same as SARM defined above
RD = 0x08  # same as DISC defined above
RIM = 0x01  # same as SIM defined above
# UI same as defined above
# XID same as defined above
# TEST same as defined above
# UIH same as defined above


def to_string(cmd, is_response=False):
    if cmd == SNRM:
        res = "SNRM"
    elif cmd == SARM:
        if is_response:
            res = "DM"
        else:
            res = "SARM"
    elif cmd == SABM:
        res = "SABM"
    elif cmd == DISC:
        if is_response:
            res = "RD"
        else:
            res = "DISC"
    elif cmd == SNRME:
        res = "SNRME"
    elif cmd == SARME:
        res = "SARME"
    elif cmd == SABME:
        res = "SABME"
    elif cmd == SIM:
        if is_response:
            res = "RIM"
        else:
            res = "SIM"
    elif cmd == UP:
        res = "UP"
    elif cmd == UI:
        res = "UI"
    elif cmd == XID:
        res = "XID"
    elif cmd == RSET:
        res = "RSET"
    elif cmd == TEST:
        res = "TEST"
    elif cmd == SM:
        res = "SM"
    elif cmd == UA:
        res = "UA"
    elif cmd == FRMR:
        res = "FRMR"
    elif cmd == UIH:
        res = "UIH"
    else:
        res = f"ERROR(0x{cmd:x})"
    return res
