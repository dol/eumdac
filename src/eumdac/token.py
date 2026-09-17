"""Module containing classes to handle the token authentication."""

from __future__ import annotations

import abc
import sys
import time
from configparser import ConfigParser
from datetime import datetime
from importlib import resources as importlib_resources
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import quote as url_quote

import requests
from requests.auth import AuthBase, HTTPBasicAuth
from requests.structures import CaseInsensitiveDict

import eumdac.common
from eumdac.auth import Creds, OAuth2Client, OAuth2TokenManager
from eumdac.config import get_config_dir
from eumdac.errors import EumdacError
from eumdac.logging import logger
from eumdac.request import post

if TYPE_CHECKING:  # pragma: no cover
    from typing import Optional

    if sys.version_info < (3, 9):
        from typing import Iterable, Mapping
    else:
        from collections.abc import Iterable, Mapping


class URLs(ConfigParser):
    """Dictionary-like ConfigParser based storage of EUMDAC related URLs"""

    def __init__(self, inifile: Optional[str] = None) -> None:
        super().__init__()
        if inifile:
            self.read(inifile)
        else:
            if sys.version_info >= (3, 9):
                with importlib_resources.as_file(
                    importlib_resources.files("eumdac") / "endpoints.ini"
                ) as path:
                    self.read(path)
            else:  # python < 3.9
                with importlib_resources.path("eumdac", "endpoints.ini") as path:
                    self.read(path)

    def get(  # type: ignore[override]
        self,
        section: str,
        option: str,
        raw: bool = False,
        vars: Optional[Mapping[str, str]] = None,
        fallback: str = "",
    ) -> str:
        """Get an option value for the given section"""
        if vars is not None:
            vars = {k: url_quote(str(v).encode()).replace("%", "%%") for k, v in vars.items()}
        return super().get(section, option, raw=raw, vars=vars, fallback=fallback)


class Credentials(NamedTuple):
    """Pair of Consumer Key and Secret authentication parameters.

    Attributes
    ----------
    - `consumer_key` : *str*
    - `consumer_secret` : *str*
    """

    consumer_key: str
    consumer_secret: str


class HTTPBearerAuth(AuthBase):
    """Attaches HTTP Bearer Authentication to the given Request object.

    Attributes
    ----------
    - `token`: *str*
        Bearer token
    """

    def __init__(self, token: str) -> None:
        """
        Parameters
        ----------
        - `token` : *str*
            Token to use for authentication
        """
        self.token = token

    def __call__(
        self, request: requests.PreparedRequest
    ) -> requests.PreparedRequest:  # type: ignore[ty:invalid-method-override]
        """Returns the given 'request' with the Bearer authentication parameter attached to the headers."""
        if not request.headers:
            request.headers = CaseInsensitiveDict({})
        request.headers["Authorization"] = f"Bearer {self.token}"
        return request


class BaseToken(metaclass=abc.ABCMeta):
    """Base class from which all eumdac authentication implementations derive"""

    urls: URLs

    @property
    @abc.abstractmethod
    def auth(self) -> AuthBase:
        raise NotImplementedError


class OAuth2Token(BaseToken):
    """EUMETSAT API OAuth2 token

    Handles the OAuth2 authorization flow, including automatic token
    refresh, recreation and persistence of tokens between sessions.
    The str representation of OAuth2Token instances will be the current
    access token value.

    Wraps an OAuth2TokenManager which performs the actual token requests,
    storing and sharing tokens with other EUMDAC sessions through a tokens
    file in eumdac's configuration directory.
    """

    def __init__(self, creds: Optional[Creds] = None, urls: Optional[URLs] = None) -> None:
        """Initializes the OAuth2Token, but does not request a token.

        Parameters
        ----------
        - `creds`: *(user, pw), optional*
            Authentication credentials in the form of a username and password
            pair, used to recreate tokens when refreshing is no longer possible.
        - `urls`: *URLs, optional*
            URLs instance to be used, will be initialized to the default if not provided.
        """
        self.urls = URLs()
        client = OAuth2Client(
            self.urls.get("oauthtoken", "cas_token_uri"),
            self.urls.get("oauthtoken", "cas_authorize_uri"),
            self.urls.get("oauthtoken", "redirect_uri"),
        )
        self.manager = OAuth2TokenManager(
            client=client,
            creds=Creds(*creds) if creds else None,
            tokens_file=get_config_dir() / "tokens",
        )

    def __str__(self) -> str:
        """Return the current token in str form."""
        token = self.manager.update_token()
        return token.access_token

    @property
    def auth(self) -> AuthBase:
        """Authentication object using the current token"""
        token = self.manager.update_token()
        return HTTPBearerAuth(token.access_token)


class AccessToken(BaseToken):
    """EUMETSAT API access token

    Handles requesting of API tokens and their renewal after expiration.
    The str representation of AccessToken instances will be the current token value.

    Attributes
    ----------
    - `request_margin` : *int*
        seconds before expiration to start requesting a new token
    """

    request_margin: int = 2  # seconds
    _expiration: int = 0
    _access_token: str = ""

    credentials: Credentials
    validity_period: int  # seconds
    urls: URLs
    cache: bool  # does nothing, cache is always on in the server

    def __init__(
        self,
        credentials: Iterable[str],
        validity: int = 86400,
        cache: bool = True,  # does nothing
        urls: Optional[URLs] = None,
    ) -> None:
        """Initializes the AccessToken, but does not request a token.

        Parameters
        ----------
        - `credentials`: *(consumer_key, consumer_secret)*
            Authentication credentials in the form of a pair of key and secret.
        - `cache`: *bool, default: False*
            Set to false to always request new tokens, even if the current one has not expired.
        - `validity`: *int*
            Validity period for tokens, in seconds
        - `urls`: *URLs, optional*
            URLs instance to be used, will be initialized to the default if not provided.
        """
        self.credentials = Credentials(*credentials)
        self.validity_period = validity
        if urls is None:
            urls = URLs()
            for opt in ("version_os", "version_browse", "version_download"):
                urls.set("DEFAULT", opt, "1.0.0")
        self.urls = urls
        print(self.urls.get("datastore", "search"))
        self.cache = cache

    def __str__(self) -> str:
        """Return the current token in str form."""
        return self.access_token

    @property
    def expiration(self) -> datetime:
        """Expiration of the current token string"""
        # Generate a token only when uninitialized
        if self._expiration == 0:
            self._update_token_data()
        return datetime.fromtimestamp(self._expiration)

    @property
    def access_token(self) -> str:
        """Token string"""
        expires_in = self._expiration - time.time()
        if expires_in > 0:
            logger.debug(f"Current token {self._access_token} expires in {expires_in} seconds.")
        else:
            # If we don't have a token, just get one
            logger.debug("Requesting new token")
            self._update_token_data()
            expires_in = self._expiration - time.time()

        # Renew token when if  there's less than request_margin time to expire
        if expires_in < self.request_margin:
            tries = 0
            previous_token = self._access_token
            logger.debug(
                f"Token expires in {expires_in:.2f}, starting renewal of {self._access_token}."
            )
            # Loop until we are sure we got the new token
            while (
                tries < 20
                and self._access_token == previous_token
                or expires_in < self.request_margin
            ):
                tries += 1
                time.sleep(0.5)
                logger.debug("Requesting new token...")
                self._update_token_data()
                logger.debug(f"Received/previous {self._access_token}/{previous_token})")
                expires_in = self._expiration - time.time()
            if tries >= 100:
                raise EumdacError(
                    f"Could not get fresh token from server, got {self._access_token}, which expires {datetime.fromtimestamp(self._expiration)}"
                )

        return self._access_token

    @property
    def auth(self) -> AuthBase:
        """Authentication object using the current token"""
        return HTTPBearerAuth(self.access_token)

    def _update_token_data(self) -> None:
        """Request a new token and renew the expiration time"""
        auth = HTTPBasicAuth(*self.credentials)
        now = time.time()
        response = post(
            self.urls.get("token", "token"),
            auth=auth,
            data={"grant_type": "client_credentials", "validity_period": self.validity_period},
            headers=eumdac.common.headers,
        )
        response.raise_for_status()
        token_data = response.json()
        self._expiration = now + token_data["expires_in"]
        self._access_token = token_data["access_token"]

    def _revoke(self) -> None:
        """Revoke the current token"""
        auth = HTTPBasicAuth(*self.credentials)
        response = post(
            self.urls.get("token", "revoke"),
            auth=auth,
            data={"grant_type": "client_credentials", "token": self._access_token},
            headers=eumdac.common.headers,
        )
        response.raise_for_status()
        self._expiration = 0
        self._access_token = ""


class AnonymousAccessToken(BaseToken):
    """Token class for anonymous access, provides no authentication parameters."""

    def __init__(self, urls: Optional[URLs] = None):
        """Init the token."""
        self.urls = urls or URLs()

    @property
    def auth(self) -> Optional[AuthBase]:
        """Return None"""
        return None
