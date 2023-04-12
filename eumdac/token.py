"""Module containing classes to handle the token authentication."""
from __future__ import annotations

import sys
import time
from configparser import ConfigParser
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import quote as url_quote

import requests
from pathlib import Path
from pkg_resources import resource_filename
from requests.auth import AuthBase, HTTPBasicAuth
import eumdac.common

from eumdac.config import get_url_path
from eumdac.errors import EumdacError

if TYPE_CHECKING:  # pragma: no cover
    from typing import Optional

    if sys.version_info < (3, 9):
        from typing import Iterable, Mapping
    else:
        from collections.abc import Iterable, Mapping


class URLs(ConfigParser):
    def __init__(self, inifile: Optional[str] = None) -> None:
        super().__init__()
        self.read(inifile or resource_filename("eumdac", "endpoints.ini"))

    def get(  # type: ignore[override]
        self,
        section: str,
        option: str,
        raw: bool = False,
        vars: Optional[Mapping[str, str]] = None,
        fallback: str = "",
    ) -> str:
        if vars is not None:
            vars = {k: url_quote(str(v).encode()).replace("%", "%%") for k, v in vars.items()}
        return super().get(section, option, raw=raw, vars=vars, fallback=fallback)


def all_url_filenames(prefix: str = "") -> Iterable[Path]:
    url_dir = get_url_path()
    glob = f"*.ini"
    if len(prefix) > 0:
        glob = f"{prefix}#*.ini"
    return sorted(url_dir.glob(glob))

def new_url_filename(name: str) -> Path:
    all_filenames = list(all_url_filenames())

    if name not in [p.stem for p in all_filenames]:
        return get_url_path() / Path(f"{name}.ini")
    else:
        raise EumdacError(f"Configuration with name {name} already exists.")

def remove_url(url_name: str):
    p = get_url_path() / Path(f"{url_name}.ini")
    if p.exists():
        p.unlink()

def resolve_url(url_name: str) -> URLs:
    return URLs(get_url_path() / Path(f"{url_name}.ini"))

class Credentials(NamedTuple):
    consumer_key: str
    consumer_secret: str


class HTTPBearerAuth(AuthBase):
    """Attaches HTTP Bearer Authentication to the given Request object.

    Attributes:
        token: Bearer token

    Arguments:
        token: Bearer token
    """

    def __init__(self, token: str) -> None:
        self.token = token

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        request.headers["authorization"] = f"Bearer {self.token}"
        return request


class AccessToken:
    """Eumetsat API access token.

    Used to handle requesting of API tokens and there refreshment after expiration.

    Attributes:
        request_margin: seconds before expiration to start re-requesting
        expires_in: seconds before token expiration
        access_token: the value of the access token

    Arguments:
        cache (default: true): if true, use data from previous request until expiration
    """

    request_margin: int = 15  # seconds
    _expiration: int = 0
    _access_token: str = ""

    credentials: Credentials
    urls: URLs
    cache: bool

    def __init__(
        self, credentials: Iterable[str], cache: bool = True, urls: Optional[URLs] = None
    ) -> None:
        self.credentials = Credentials(*credentials)
        self.urls = urls or URLs()
        self.cache = cache

    def __str__(self) -> str:
        return self.access_token

    @property
    def expiration(self) -> datetime:
        """Expiration of the current token string"""
        return datetime.fromtimestamp(self._expiration)

    @property
    def access_token(self) -> str:
        """Token string"""
        expires_in = self._expiration - time.time()
        if not self.cache or expires_in < self.request_margin:
            self._update_token_data()
        return self._access_token

    @property
    def auth(self) -> AuthBase:
        return HTTPBearerAuth(self.access_token)

    def _update_token_data(self) -> None:
        auth = HTTPBasicAuth(*self.credentials)
        now = time.time()
        response = requests.post(
            self.urls.get("token", "token"),
            auth=auth,
            data={"grant_type": "client_credentials"},
            headers=eumdac.common.headers,
        )
        response.raise_for_status()
        token_data = response.json()
        self._expiration = now + token_data["expires_in"]
        self._access_token = token_data["access_token"]


class AnonymousAccessToken:
    def __init__(self, urls: Optional[URLs] = None):
        self.auth = None
        self.urls = urls or URLs()
