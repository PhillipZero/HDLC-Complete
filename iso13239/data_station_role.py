"""
Unbalanced Procedures:
    Primary station sends commands, receives responses and is responsible
    for the data link layer error recovery

    Secondary station receives commands, sends responses and may initiate
    data link layer error recovery.

Balanced Procedures:
    Combined stations send both commands and responses, receive both
    commands and responses and are responsbile for data link layer error
    recovery.

Connectionless Procedures:
    Control station sends commands, receives responses but does not
    support any form of data link layer connection
    establishment/termination, flow control, acknowledgement or error
    recovery

    Tributary stations receive commands, send responses but does not
    support any form of data link layer connection
    establishment/termination, flow control, acknowledgement or error
    recovery

    Peer stations, send both command and responses, receive both commands
    and responses but are not responsible for any form of data link layer
    connection establishment/termination, flow control, acknowledgement
    or error recovery
"""

# 6.1 Types of data stations
PRIMARY = "primary"
CONTROL = "control"
SECONDARY = "secondary"
TRIBUTARY = "tributary"
COMBINED = "combined"
PEER = "peer"
