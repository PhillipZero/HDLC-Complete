# HDLC
This is a full implementation of High-level data link control - ISO/IEC 13239
## Setup virtual environment

### Linux or Mac OS

    cd hdlc
    python3 -m venv <path_to_hdlc>/venv
    source ./venv/bin/activate
    pip3 install -r requirements.txt

### Windows

    cd hdlc
    python3 -m venv <path_to_hdlc>/venv
    .\venv\Scripts\activate
    pip3 install -r requirements.txt

## Run the tests

By default the tests are configured to use virtual serial ports. 

    cd tests
    python3 -m unittest discover -v


### Using RS-232 serial ports

To run the tests using RS-232 serial ports open 
<code><path_to_hdlc>tests/configs/serial_port_configuration.yml</code> and
modify the names of the serial ports and set the baud_rate and other variables
to your desired values then modify line 48 of 
<code>tests/test_annex.py</code> and line 58 of
<code>tests/test_hdlc_interface.py</code> to be:

    serial_port_configuration_filename = os.path.join("configs",
        "serial_port_configuration.yml")

#### Modifying <code>serial_port_configuration.yml</code>

Change the "name" values to match your serial port device names. For example 
to configure for Windows using COM3 and COM4:

    serial_ports:
      - name: "/dev/tty.usbserial-FT9H7E5S"
      - name: "/dev/tty.usbserial-FTC1H4YJ"

change to 

    serial_ports:
      - name: "COM3"
      - name: "COM4"

## HDLC Configuration File

The HDLC configuration is defined in a configuration file. A complete file 
description is below. If an entry is missing from a configuration file the 
default value will be used.

    class_of_procedures:
      - designation: "BCC"
        station_role: "peer"
        data_communication: "TWS"
    optional_functions:
        - ["1", "12"]
    unique_identifier: 0
    address: 0
    group_addresses: []
    maximum_information_field_length_bits_rx: 0
    maximum_information_field_length_bits_tx: 0
    window_size_frames_rx: 7
    window_size_frames_tx: 7
    ack_timer_ms: 2000
    retransmission_attempts: 4
    reply_delay_ms: 100
    port_number: 0
    number_of_protected_bits: 0
    address_field_count: 1
    supported_frame_format_types: []
    support_frame_format_only: False
    intra_frame_timeout_ms: 0
    ack_every_n_frames: 0

### Fields
* <code>class_of_procedures</code> is a required field which defines the HDLC 
  class type, station role and data communications characteristics. The 
  file may contain a list of <code>class_of_procedures</code> values, if more 
  than one is present the first is used by default. The field consists of a 
  list of three sub-fields:
  * <code>designation</code> Valid values are UNC, UAC, BAC, UCC and BCC. 
    See 6.6.1 Designations for more information.
  * <code>station_role</code> Each designation requires a station role. 
    Valid values are Primary, Secondary, Combined, Control, Tributary or 
    Peer. See 6.9 Conformatnce to the HDLC classes of procedures for 
    information about valid station roles for each designation.
  * <code>data_communication</code> specifies if the data channel is two-way 
    synchronous (TWS) or two-way alternate (TWA). Valid values are TWS or TWA
* <code>optional_functions</code> consists of a list of list of Options. 
  If more than one list of Options is specified the first list is used by 
  default. Valid option values are defined in Table 13 - Optional functions. 
  Defaults to an empty list.
* <code>unique_identifier</code> Default value of 0 assigns a random integer 
  in the range of 1-2^32. This value is used only with Option 1 - XID.
* <code>address</code> The address must be unique on the data link. Link 
  addresses may be negotiated using Option 1 - XID. Default value of 0 
  assigns a random address in the range of 1-245.  
* <code>group_addresses</code> A station may be assigned group addresses 
  used for receiving broadcast messages. Defaults to an empty list.
* <code>maximum_information_field_length_bits_rx</code> defines the incoming 
  buffer size for receiving frame data. Default value of 0 means unlimited 
  memory is available.
* <code>maximum_information_field_length_bits_tx</code> defines the outgoing 
  buffer size for transmitting frame data. Default value of 0 means unlimited 
  memory is available.
* <code>window_size_frames_rx</code> defines the number of frames that may 
  be buffered waiting to be read by the station. If the station receives an 
  incoming message while the buffer is full it will be dropped. Defaults to 7.
* <code>window_size_frames_tx</code> defines the number of frames that may 
  be buffered waiting to be transmitted by the station. Defaults to 7.
* <code>ack_timer_ms</code> the number of milliseconds a station will wait 
  for an acknowledgement before identifying a transmitted I frame as lost. 
  This value must be greater than twice the data link's round-trip plus 
  processing time. Defaults to 2000.
* <code>retransmission_attempts</code> the number of times an I frame will 
  be transmitted without receiving an acknowledgement before identifying the 
  link as down. Defaults to 4 
* <code>reply_delay_ms</code> the number of milliseconds a station will 
  buffer outgoing S frames before transmitting. Defaults to 100 
* <code>port_number</code> a field in data exchanged when using Option 1 - 
  XID. Not used in the standard. Defaults to 0
* <code>number_of_protected_bits</code> the number of bits protected by the 
  Frame Check Sequence (FCS) when using Option 20 - UIH
* <code>address_field_count</code> the number of address fields present in 
  the frames. Defaults to 1.
* <code>supported_frame_format_types</code> a list of supported frame format 
  types. If more than one frame format is supported the first in the list is 
  the starting frame format type. Defaults to an empty list. 
* <code>support_frame_format_only</code> used only in conjunction with 
  <code>supported_frame_format_types</code>. If set to True then basic frame 
  format frames are not supported. Defaults to False.
* <code>intra_frame_timeout_ms</code> the maximum number of milliseconds 
  between received bytes before the Data Link Layer (DLL) aborts the frame. 
* <code>ack_every_n_frames</code> the number of I frames to receive before 
  sending S frame acknowledgement. A value of 0 acknowledges every received 
  frame. Defaults to 0
