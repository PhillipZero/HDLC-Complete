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
import logging
import logging.handlers
import os
import sys

"""
PyCharm custom log format documentation:
    https://github.com/JetBrains/ideolog/wiki/Custom-Log-Formats

To configure PyCharm for the format used by this logging setup:
    Preferences -> Editor -> Log Highlighting

    Log Formats
        Message Pattern:
            %(asctime)s %(levelname)-30s %(name)-8s %(message)s
        Messate Start Pattern:
            ^d 
        Time Format:
            yyyy-MM-dd HH:mm:ss,SSS

    Patterns
        Pattern:
            ^.*(backslash)|D(EBUG).*$
            ^.*(backslash)|E(RROR).*$
"""


def setup_logging(name, logfile, append=False, console_output=True):
    logfile = os.path.join("logs", logfile)
    if os.path.isfile(logfile) and not append:
        os.remove(logfile)

    formatter = logging.Formatter("%(asctime)s|%(levelname)s\t"
                                  "%(name)s:\t%(message)s")

    logger = logging.getLogger(name)
    while logger.hasHandlers():
        hndl = logger.handlers[-1]
        logger.removeHandler(hndl)
        hndl.flush()
        hndl.close()

    root_dir = os.path.join(os.path.split(logfile)[0])
    if not os.path.isdir(root_dir):
        os.makedirs(root_dir)

    # create a file handle and add a formatter
    fh = logging.FileHandler(logfile, "a", encoding="utf-8")
    # add handler to logger object
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    if console_output:
        # add logging to stdout
        ch = logging.StreamHandler(sys.stdout)
        # limit console messages to INFO
        ch.setLevel(logging.INFO)
        ch.setFormatter(formatter)
        logger.addHandler(ch)

    logger.setLevel(logging.INFO)
    if not append:
        logger.info(f"removed {logfile}")
    logger.info(f"logging to {logfile}")
    return logger
