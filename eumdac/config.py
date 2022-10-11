import argparse
import os
import re

from pathlib import Path
from typing import Iterable, Optional, Callable

from eumdac.logging import logger


def get_config_dir() -> Path:
    return Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))


def get_credentials_path() -> Path:
    return get_config_dir() / "credentials"
