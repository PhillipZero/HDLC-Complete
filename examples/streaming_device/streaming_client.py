import logging
import os
import sys
import threading
import time

sys.path.append('../..')

from support import hdlc_interface, serial_port_configuration
from iso13239 import logging_setup


DEFAULT_CLASS = "bac"
IPC_PORT = 35446


def run(do_stop, running, sys_info_fname, sp_config_fname,
        record_filename, serial_filename, serv_addr, start_stop_evt,
        toggle_evt):
    """
    This thread creates an HDLC client which reads a stream of UI frames from 
    the streaming server

    :param do_stop:
    :param running:
    :param sys_info_fname:
    :param sp_config_fname:
    :param record_filename:
    :param serial_filename:
    :param serv_addr:
    :param start_stop_evt:
    :param toggle_evt:
    :return:
    """
    # setup logging
    log_filename = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "streaming_client.log"))
    logger = logging_setup.setup_logging("unittest", log_filename)
    logger.setLevel(logging.DEBUG)

    hdlcif = hdlc_interface.HdlcInterface(sys_info_fname, sp_config_fname,
                                          record_filename, serial_filename,
                                          logger, do_stop)
    client_obj = hdlcif.create_new_hdlc_client(1, IPC_PORT)
    if not client_obj:
        do_stop.set()
        return False

    client_obj.open()

    ress = client_obj.setup_data_link(serv_addr, blocking=True)
    if ress == client_obj.FAILED:
        logger.error("Failed to connect to Streaming Server")
        client_obj.flush()
        do_stop.set()
        return False

    running.set()

    while not do_stop.is_set():
        resr = client_obj.recv()
        if resr:
            logger.info(f"recv: {resr}")
        if toggle_evt.is_set():
            toggle_evt.clear()
            client_obj.write(serv_addr, b"t")
        if start_stop_evt.is_set():
            start_stop_evt.clear()
            client_obj.write(serv_addr, b"s")
        time.sleep(0.01)
        pass

    client_obj.close()
    running.clear()
    return True


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=f"Client reads data streamed "
                                                 f"by the Streaming Server")
    parser.add_argument("-a", "--server-address",
                        default="1",
                        help="Address of the server. Default is %(default)s")
    parser.add_argument("-c", "--config",
                        default="streaming_client_configuration.yml",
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
                                "streaming_client_message.log")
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
    # event to send start/stop command
    start_stop_evt = threading.Event()
    # event to toggle output
    toggle_evt = threading.Event()

    # start the thread
    runt = threading.Thread(target=run,
                         args=(do_stop_evt, running_evt, config_info_fname,
                               sp_fname, record_fname, serial_fname,
                               int(args.server_address),
                               start_stop_evt, toggle_evt))
    runt.start()

    # wait for the thread to startup or error out
    while not running_evt.is_set() and not do_stop_evt.is_set():
        time.sleep(0.01)

    run_res = os.EX_DATAERR

    print("Type q to quit ...")
    while not do_stop_evt.is_set():
        try:
            cmd = input("> ")
            cmd = cmd.strip().lower()
        except KeyboardInterrupt:
            run_res = os.EX_OK
            break

        if cmd == "q":
            run_res = os.EX_OK
            break
        elif cmd == "s":
            start_stop_evt.set()
        elif cmd == "t":
            toggle_evt.set()

    print("exiting.")
    do_stop_evt.set()
    runt.join()
    sys.exit(run_res)
