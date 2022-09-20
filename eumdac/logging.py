import sys
import logging
from typing import Iterable


class CustomFormatter(logging.Formatter):
    """Logging colored formatter, adapted from https://stackoverflow.com/a/56944256/3638629"""

    grey = "\x1b[38;21;1m"
    blue = "\x1b[94;1m"
    yellow = "\x1b[93;1m"
    bold_red = "\x1b[31;1m"
    bold_red_underline = "\x1b[31;1;4m"
    reset = "\x1b[0m"

    def __init__(self, fmt: str):
        super().__init__()
        self.fmt = fmt
        self.formats = (
            {
                logging.INFO: self.grey + self.fmt + self.reset,
                logging.DEBUG: self.blue + self.fmt + self.reset,
                logging.WARNING: self.yellow + self.fmt + self.reset,
                logging.ERROR: self.bold_red + self.fmt + self.reset,
                logging.CRITICAL: self.bold_red_underline + self.fmt + self.reset,
            }
            if sys.stdout.isatty() and sys.stderr.isatty()
            else {
                logging.INFO: self.fmt,
                logging.DEBUG: self.fmt,
                logging.WARNING: self.fmt,
                logging.ERROR: self.fmt,
                logging.CRITICAL: self.fmt,
            }
        )

    def format(self, record: logging.LogRecord) -> str:
        log_fmt = self.formats.get(record.levelno)
        formatter = logging.Formatter(log_fmt)
        return formatter.format(record)


class LevelFilter(logging.Filter):
    def __init__(self, levels: Iterable[str]):
        self.levels = levels

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelname in self.levels


logger = logging.getLogger(__package__)


def init_logger(level: str = "INFO") -> None:
    """
    initialize global logger
    note: this is not threadsafe
    """
    loglevels = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }

    global logger

    logger = logging.getLogger(__package__)
    logger.handlers.clear()
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.addFilter(LevelFilter(["INFO", "WARNING"]))

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.addFilter(
        LevelFilter(
            [
                "DEBUG",
                "ERROR",
                "CRITICAL",
            ]
        )
    )

    if sys.stdout.isatty():
        if level in ["DEBUG"]:
            formatter = CustomFormatter(
                "%(asctime)s | %(threadName)s | "
                "%(funcName)s:%(lineno)d - %(levelname)-8s - %(message)s"
            )
        else:
            formatter = CustomFormatter("%(asctime)s | %(message)s")
    else:
        formatter = CustomFormatter("%(message)s")

    stdout_handler.setFormatter(formatter)
    stderr_handler.setFormatter(formatter)
    logger.addHandler(stdout_handler)
    logger.addHandler(stderr_handler)
    logger.setLevel(loglevels[level])
