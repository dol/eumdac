"""Module containing helper functions related to eumdac configuration files"""

import os
from configparser import ConfigParser
from pathlib import Path

import eumdac
from eumdac.logging import logger

EUMDAC_ENV_PREFIX = "EUMDAC_"

# reserved env vars that are handled specially (not endpoint overrides)
_RESERVED = frozenset(
    {
        "EUMDAC_CONFIG_DIR",
        "EUMDAC_ENDPOINTS",
        "EUMDAC_USER",
        "EUMDAC_PW",
    }
)

# Configuration for download_app.py
download_app_max_chunk_download_attempts = 5

# Configuration for tailor_app.py
tailor_app_quota_percentage_warning = 90
tailor_app_max_retries = 5

# Standard headers that will be used by eumdac requests
headers = {
    "referer": "EUMDAC.LIB",
    "User-Agent": f"{eumdac.__title__}/{eumdac.__version__}",
}


def get_config_dir() -> Path:
    """Path to the configuration directory of eumdac"""
    eumdac_dir = Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))
    eumdac_dir.mkdir(exist_ok=True)
    return eumdac_dir


def get_credentials_path() -> Path:
    """Path to the credentials of eumdac"""
    return get_config_dir() / "credentials"


def get_url_path() -> Path:
    """Path to the tailor configurations of eumdac"""
    r = get_config_dir() / "url"
    r.mkdir(parents=True, exist_ok=True)
    return r


def get_endpoints_file_override() -> Path | None:
    """Optional override for the endpoints.ini location via $EUMDAC_ENDPOINTS."""
    return Path(os.environ["EUMDAC_ENDPOINTS"]) if "EUMDAC_ENDPOINTS" in os.environ else None


def apply_env_overrides(parser: ConfigParser) -> None:
    """Apply $EUMDAC_* environment variables onto a loaded ConfigParser.

    Env vars map as EUMDAC_<SECTION>_<KEY> (only KEY and no SECTION = DEFAULT section).
    Keys are matched case-insensitively; '_' in a key may also match ' '
    (e.g. 'download product'). Unknown variables are ignored with a warning.
    """
    for name, value in sorted(os.environ.items()):
        if (
            not name.startswith(EUMDAC_ENV_PREFIX)
            or name.startswith("EUMDAC_TESTING_")
            or name in _RESERVED
        ):
            continue
        parts = name[len(EUMDAC_ENV_PREFIX) :].lower().split("_", 1)
        section = parser.default_section if len(parts) == 1 else parts[0]
        candidate = parts[-1]

        if not parser.has_section(section) and section != parser.default_section:
            logger.warning("%s ignored: unknown section [%s]", name, section)
            continue
        # tolerate keys spelled with spaces in the ini
        if not parser.has_option(section, candidate):
            candidate = candidate.replace("_", " ")
        if not parser.has_option(section, candidate):
            logger.warning("%s ignored: no matching option in [%s]", name, section)
            continue
        parser.set(section, candidate, value)
        logger.debug("config override from %s: [%s] %s", name, section, candidate)
