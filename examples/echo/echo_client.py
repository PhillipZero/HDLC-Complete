import logging
import os
import sys
import threading

sys.path.append('../..')

from support import hdlc_interface, serial_port_configuration
from iso13239 import class_designations as cd
from iso13239 import logging_setup


DEFAULT_CLASS = "unc"
IPC_PORT = 35441


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=f"Client connects to server "
                                                 f"and sends text input")
    parser.add_argument("-a", "--server-address",
                        default="1",
                        help="Address of the server. Default is %(default)s")
    parser.add_argument("-c", "--config",
                        default="echo_client_configuration.yml",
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

    # setup logging
    log_filename = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                                "echo_client.log"))
    logger = logging_setup.setup_logging("unittest", log_filename)
    logger.setLevel(logging.DEBUG)

    do_stop = threading.Event()

    # read the system information file. This defines the type of station,
    # data communication and address. Additional values may be assigned. See
    # tests/configs/example_test_configuration_1.yml
    sys_info_fname = os.path.abspath(os.path.join(os.path.dirname(__file__),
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

    record_fname = os.path.join(os.path.dirname(__file__), "echo_message.log")
    serial_filename = os.path.join(os.path.dirname(__file__),
                                   "echo.serial")

    hdlcif = hdlc_interface.HdlcInterface(sys_info_fname, sp_fname,
                                          record_fname, serial_filename,
                                          logger, do_stop)
    client_obj = hdlcif.create_new_hdlc_client(1, IPC_PORT)
    if not client_obj:
        sys.exit(os.EX_DATAERR)

    serv_addr = int(args.server_address)
    run_res = os.EX_DATAERR

    client_obj.open()
    ress = client_obj.setup_data_link(serv_addr, blocking=True)
    if ress == client_obj.FAILED:
        logger.error("Failed to connect to Echo Server")
        client_obj.flush()
        do_stop.set()
        sys.exit(run_res)

    logger.debug("*"*80)
    print("Commands:")
    print("  i to input data")
    print("  q to quit")
    while not do_stop.is_set():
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
        elif cmd in ['i', 'I']:
            msg = input("i frame data: ")
            msg = msg.strip()
            if not msg:
                logger.info(f"no message")
                continue
            resr = client_obj.write(serv_addr, bytearray(msg, "utf-8"),
                                    blocking=True)
            logger.debug(f"write result: {resr}")
            if client_obj.system_information.designation in [cd.UNC, cd.UAC]:
                client_obj.ready()
            echo = client_obj.read(blocking=True)
            if echo:
                logger.info(f"echo response: \"{echo.decode('utf-8')}\"")
            else:
                logger.info(f"echo failed")

    client_obj.disconnect_data_link(serv_addr)
    client_obj.flush()
    client_obj.close()
    print("exiting.")
    do_stop.set()
    sys.exit(run_res)
