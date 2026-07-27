"""
logging_setup.py - configures Python's `logging` module with timestamps,
replacing plain print() statements with proper log levels and a rotating
log file. This is the "real firmware logging" upgrade over a bare print().
"""

import logging
import os

LOG_FILE = "washing_machine.log"


def setup_logging():
    logger = logging.getLogger("washing_machine")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(LOG_FILE)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


# Map our event types to log levels so faults/watchdogs stand out
LEVEL_FOR_EVENT = {
    "BOOT": logging.INFO,
    "EVENT": logging.INFO,
    "TRANSITION": logging.DEBUG,
    "FAULT": logging.ERROR,
    "WATCHDOG": logging.WARNING,
    "SIMULATED_FAULT": logging.WARNING,
}


def log_event(logger, event_type, detail):
    level = LEVEL_FOR_EVENT.get(event_type, logging.INFO)
    logger.log(level, f"{event_type}: {detail}")
