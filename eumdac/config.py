import os
import re
from pathlib import Path
from eumdac.logging import logger
from eumdac.errors import EumdacError
from typing import Iterable


def get_config_dir() -> Path:
    return Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))


def load_credentials() -> Iterable[str]:
    config_dir = Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))
    credentials_path = config_dir / "credentials"
    try:
        content = credentials_path.read_text()
    except FileNotFoundError:
        logger.error("No credentials found! Please set credentials!")
    match = re.match(r"(\w+),(\w+)$", content)
    if match is None:
        raise EumdacError(f'Corrupted file "{credentials_path}"! Please reset credentials!')
    return match.groups()
