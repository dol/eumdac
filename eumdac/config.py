import argparse
import os
import re
from pathlib import Path
from eumdac.logging import logger
from eumdac.errors import EumdacError
from typing import Iterable, Optional, Callable


def get_config_dir() -> Path:
    return Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))


def get_credentials_path() -> Path:
    return get_config_dir() / "credentials"


def load_credentials(parser: Optional[argparse.ArgumentParser]) -> Iterable[str]:
    credentials_path = get_credentials_path()

    log_func: Callable[[str], None] = logger.error
    if parser:
        log_func = parser.error

    try:
        content = credentials_path.read_text()
    except FileNotFoundError:
        log_func("No credentials found! Please set credentials!")
    match = re.match(r"(\w+),(\w+)$", content)
    if match is None:
        log_func(f'Corrupted file "{credentials_path}"! Please reset credentials!')
        return []
    return match.groups()
