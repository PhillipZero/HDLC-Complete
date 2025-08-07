import logging
import os
import string
import sys
import threading
import time

sys.path.append('../..')

from support import hdlc_interface, serial_port_configuration
from iso13239 import address_field as af
from iso13239 import logging_setup


DEFAULT_CLASS = "bac"
IPC_PORT = 35446


def run(do_stop, running, sys_info_fname, sp_config_fname,
        record_filename, serial_filename):
    """
    This thread creates an HDLC client which send()s a UI frame every second.

    :param do_stop:
    :param running:
    :param sys_info_fname:
    :param sp_config_fname:
    :param record_filename:
    :param serial_filename:
    :return:
    """
    # setup logging
    log_filename = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "streaming_server.log"))
    logger = logging_setup.setup_logging("unittest", log_filename)
    logger.setLevel(logging.DEBUG)

    hdlcif = hdlc_interface.HdlcInterface(sys_info_fname, sp_config_fname,
                                          record_filename, serial_filename,
                                          logger, do_stop)
    serv_obj = hdlcif.create_new_hdlc_client(0, IPC_PORT)
    if not serv_obj:
        do_stop.set()
        return False

    serv_obj.open()

    running.set()

    count = 0
    stream = True
    numeric = True
    alphabet = list(string.ascii_uppercase)
    read_hz = 5

    while not do_stop.is_set():
        if stream:
            if numeric:
                rdata = bytearray(f"{count} message".encode("utf-8"))
            else:
                letter = alphabet[count % len(alphabet)]
                rdata = bytearray(f"{letter} message ".encode("utf-8"))
            count += 1
            resw = serv_obj.stream(af.AddressField.ALL_STATION_INT, rdata)
            logger.debug(f"send result: {resw}")

        # check the control channel frequently
        for ii in range(read_hz):
            in_cmd = serv_obj.read(blocking=False)
            if in_cmd:
                if in_cmd == b"s":
                    if stream:
                        stream = False
                    else:
                        stream = True
                elif in_cmd == b"t":
                    if numeric:
                        numeric = False
                    else:
                        numeric = True
            time.sleep(1.0 / read_hz)
        pass

    serv_obj.close()
    running.clear()
    return True


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=f"Server streams data")
    parser.add_argument("-c", "--config",
                        default="streaming_server_configuration.yml",
                        help="Configuration filename. Default is %(default)s")
    parser.add_argument("-l", "--class-name",
                        default=DEFAULT_CLASS,
                        help="HDLC class name. Default is %(default)s")
    parser.add_argument("-s", "--serial-config",
                        default="",
                        help="Serial port configuration filename, required if "
                             "command line \"--type custom\" is specified, "
                             "otherwise ignored.")
    parser.add_argument("-t", "--type",
                        default="ipc",
                        help="Type of serial port to use; ipc, rs232 or "
                             "custom. If custom then "
                             "\"--serial-config <filename>\" must be "
                             "specified. Default is %(default)s")

    args = parser.parse_args()

    if args.type == "ipc":
        serial_config = "serial_port_configuration_ipc.yml"
    elif args.type == "rs232":
        serial_config = "serial_port_configuration.yml"
    elif args.type == "custom":
        serial_config = args.serial_config
    else:
        sys.exit(os.EX_USAGE)

    # read the system information file. This defines the type of station,
    # data communication and address. Additional values may be assigned. See
    # tests/configs/example_test_configuration_1.yml
    config_info_fname = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                     args.class_name, args.config))

    # read the serial port configuration file. This defines the serial port
    # type; rs232, virtual, ipc; along with serial port settings. See:
    # tests/configs/serial_port_configuration.yml
    # tests/configs/serial_port_configuration_ipc.yml
    # tests/configs/serial_port_configuration_virtual.yml
    sp_fname = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                            serial_config))
    spc = serial_port_configuration.SerialPortConfiguration()
    res = spc.read(sp_fname)
    if not res:
        sys.exit(os.EX_CONFIG)

    record_fname = os.path.join(os.path.dirname(__file__),
                                "streaming_device_message.log")
    # clean previoius record file
    if os.path.isfile(record_fname):
        print(f"removed {record_fname}")
        os.remove(record_fname)

    serial_fname = os.path.join(os.path.dirname(__file__),
                                "streaming_device.serial")

    # this event is used to notify the thread it is time to exit
    do_stop_evt = threading.Event()
    # this event is set by the thread when it has completed initializing all
    # variables
    running_evt = threading.Event()

    # start the thread
    runt = threading.Thread(target=run,
                         args=(do_stop_evt, running_evt, config_info_fname,
                               sp_fname, record_fname, serial_fname))
    runt.start()

    # wait for the thread to startup or error out
    while not running_evt.is_set() and not do_stop_evt.is_set():
        time.sleep(0.01)

    run_res = os.EX_DATAERR

    print("Type q to quit ...")
    while not do_stop_evt.is_set():
        try:
            cmd = input("> ")
        except KeyboardInterrupt:
            run_res = os.EX_OK
            break

        # remove trailing white spaces
        cmd = cmd.strip()

        if cmd in ['q', 'Q']:
            run_res = os.EX_OK
            break

    print("exiting.")
    do_stop_evt.set()
    runt.join()
    sys.exit(run_res)
