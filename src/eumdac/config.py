"""Module containing helper functions related to eumdac configuration files"""

import os
import re
from collections.abc import Iterator
from configparser import ConfigParser
from importlib import resources as importlib_resources
from pathlib import Path
from typing import Any

import eumdac
from eumdac.logging import logger

ENV_PREFIX = "EUMDAC_"

# reserved env vars: exposed as Config properties, not config keys
_RESERVED = frozenset({"EUMDAC_HOME", "EUMDAC_ENDPOINTS", "EUMDAC_USER", "EUMDAC_PW"})

DEFAULTS: dict[str, str] = {
    # --- Download ---
    # Max attempts to fetch a single chunk before giving up
    "download_app_max_chunk_download_attempts": "5",
    # --- Tailoring ---
    # Percentage of quota used that triggers a warning
    "tailor_app_quota_percentage_warning": "90",
    # Max retry attempts for tailor requests
    "tailor_app_max_retries": "5",
    # --- Throttling (application-level, 429 handling) ---
    # Seconds to sleep when the API reports "Maximum number of connections exceeded"
    "throttle_max_connections_wait_seconds": "20",
    # Seconds to sleep when the API reports "Maximum number of requests exceeded"
    "throttle_max_requests_wait_seconds": "1",
    # --- Requests (transport-level, connection handling) ---
    # Total retry attempts for connection errors
    "request_max_retries": "3",
    # Multiplier for urllib3 exponential backoff (e.g., 0.3s, 0.6s...)
    "request_backoff_factor": "0.3",
    # --- Headers ---
    # Referer sent with library requests
    "headers_referer": "EUMDAC.LIB",
    # User-Agent identifying the library version
    "headers_user_agent": f"{eumdac.__title__}/{eumdac.__version__}",
}

_INTERP = re.compile(r"%\(([^)]*)\)s")


class Config:
    """Effective eumdac configuration.

    Lookup is by flat option name: [download_app] max_attempts becomes
    download_app_max_attempts, overridable via
    $EUMDAC_DOWNLOAD_APP_MAX_ATTEMPTS.

    Precedence: DEFAULTS <- endpoints.ini <- $EUMDAC_* env overrides,
    with %(name)s references resolved afterwards (unknown names are left
    in place as call-site placeholders, e.g. %(collection_id)s).
    """

    def __init__(self, env: dict[str, str] | None = None) -> None:
        self._env = os.environ if env is None else env
        self._raw: dict[str, tuple[str, str]] = {k: ("", v) for k, v in DEFAULTS.items()}
        self._raw.update(self._read_endpoints_file())
        values = {k: v[1] for k, v in self._raw.items()}
        overrides = self._read_env_overrides(values)
        self._raw.update({k: ("", v) for k, v in overrides.items()})
        self._values = {
            k: self._resolve(section, value, ()) for k, (section, value) in self._raw.items()
        }

    # --- lookups ---------------------------------------------------------

    def __getitem__(self, name: str) -> str:
        try:
            return self._values[name.lower()]
        except KeyError:
            raise KeyError(
                f"unknown config key '{name}', available: {sorted(self._values)}"
            ) from None

    def __setitem__(self, name: str, value: str) -> None:
        key = name.lower()
        if key not in self._values:
            raise KeyError(f"cannot set unknown config key '{key}'")
        self._values[key] = value

    def __contains__(self, name: str) -> bool:
        return name.lower() in self._values

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __getattr__(self, name: str) -> str:
        if name.startswith("__"):
            raise AttributeError(name)
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"unknown config key '{name}'") from None

    def get(self, name: str, fallback: Any = None) -> Any:
        return self._values.get(name.lower(), fallback)

    def with_overrides(self, **overrides: str) -> "Config":
        """Return a new Config with the given keys overridden.

        All values are re-resolved afterwards, so overriding a key that
        others interpolate (e.g. ``version_os``) also updates every key
        referencing it (e.g. ``datastore_search``). Unknown keys raise
        KeyError, same as __setitem__.
        """
        unknown = [k for k in overrides if k.lower() not in self._values]
        if unknown:
            raise KeyError(f"cannot override unknown config key(s): {sorted(unknown)}")
        clone = Config.__new__(Config)
        clone._env = self._env
        clone._raw = dict(self._raw)
        clone._raw.update({k.lower(): ("", v) for k, v in overrides.items()})
        clone._values = {
            k: clone._resolve(section, value, ()) for k, (section, value) in clone._raw.items()
        }
        return clone

    # --- properties ------------------------------------------------------

    @property
    def eumdac_home(self) -> Path:
        """Configuration directory of eumdac ($EUMDAC_HOME override)"""
        path = Path(self._env.get("EUMDAC_HOME", Path.home() / ".eumdac"))
        path.mkdir(exist_ok=True)
        return path

    @property
    def endpoints_path(self) -> Path:
        """Location of the endpoints.ini: $EUMDAC_ENDPOINTS override,
        otherwise the packaged default."""
        override = self._env.get("EUMDAC_ENDPOINTS")
        if override:
            return Path(override)
        with importlib_resources.as_file(
            importlib_resources.files("eumdac") / "endpoints.ini"
        ) as packaged:
            return packaged

    @property
    def headers(self) -> dict[str, str]:
        """Standard headers that will be used by eumdac requests.

        Read-only view: a fresh dict is built on every access from the
        `headers_referer` and `headers_user_agent` config keys, so mutating
        the returned dict is a silent no-op -- it has no effect on future
        requests.

        To change a header, write the underlying key instead:

            config["headers_referer"] = "EUMDAC.CLI"
        """
        return {
            "referer": self["headers_referer"],
            "User-Agent": self["headers_user_agent"],
        }

    # --- internals -------------------------------------------------------
    def _read_endpoints_file(self) -> dict[str, tuple[str, str]]:
        parser = ConfigParser(interpolation=None)
        parser.read(self.endpoints_path)
        raw: dict[str, tuple[str, str]] = {}
        defaults = dict(parser.defaults())
        for key, value in defaults.items():
            raw[key.replace(" ", "_")] = ("", value)
        for section in parser.sections():
            for key, value in parser.items(section):
                if key in defaults and defaults[key] == value:
                    continue
                raw[f"{section}_{key.replace(' ', '_')}"] = (section, value)
        return raw

    def _resolve(self, section: str, value: str, stack: tuple[str, ...]) -> str:
        """Resolve %(name)s references against other config keys.

        Same-section option first, then a bare (DEFAULT) key. Unknown
        names are left in place (call-site placeholders for URLs).
        """

        def repl(match: re.Match[str]) -> str:
            name = match.group(1).replace(" ", "_").lower()
            for candidate in (f"{section}_{name}", name):
                if candidate in self._raw:
                    if candidate in stack:
                        raise ValueError(f"circular reference: {' -> '.join(stack + (candidate,))}")
                    inner_section, inner_value = self._raw[candidate]
                    return self._resolve(inner_section, inner_value, stack + (candidate,))
            return match.group(0)

        return _INTERP.sub(repl, value)

    def _read_env_overrides(self, values: dict[str, str]) -> dict[str, str]:
        overrides: dict[str, str] = {}
        for name, value in sorted(self._env.items()):
            if (
                not name.startswith(ENV_PREFIX)
                or name.startswith("EUMDAC_TESTING_")
                or name in _RESERVED
            ):
                continue
            key = name[len(ENV_PREFIX) :].lower()
            if key not in values:
                logger.warning("%s ignored: no matching config key '%s'", name, key)
                continue
            overrides[key] = value
            logger.debug("config override from %s", name)
        return overrides


class _ConfigProxy:
    """Lazy stand-in for the shared Config instance."""

    @property
    def _cfg(self) -> Config:
        global _config_instance
        if _config_instance is None:
            _config_instance = Config()
        return _config_instance

    def __getitem__(self, name: str) -> str:
        return self._cfg[name]

    def __setitem__(self, name: str, value: str) -> None:
        self._cfg[name] = value

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cfg, name)

    def __call__(self) -> Config:
        return self._cfg

    def __contains__(self, name: str) -> bool:
        return name in self._cfg


_config_instance: Config | None = None
config = _ConfigProxy()


def reset_config() -> None:
    """Discard the cached Config; next access rebuilds from env/files."""
    global _config_instance
    _config_instance = None
