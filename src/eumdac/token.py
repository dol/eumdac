"""Module containing classes to handle the token authentication."""

import abc
import os
import time
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote as url_quote

import requests
from requests.auth import AuthBase, HTTPBasicAuth
from requests.structures import CaseInsensitiveDict

from eumdac.auth import Creds, OAuth2Client, OAuth2TokenManager
from eumdac.config import Config, config
from eumdac.errors import EumdacError
from eumdac.logging import logger
from eumdac.request import post


class URLs:
    """Dictionary-like storage of EUMDAC related URLs"""

    def __init__(self, source: Config | Path | str | None = None) -> None:
        if source is None:
            self._config = config()
        elif isinstance(source, (Path, str)):
            env = {**os.environ, "EUMDAC_ENDPOINTS": str(source)}
            self._config = Config(env=env)
        else:
            self._config = source

    def set(self, section: str, option: str, value: str) -> None:
        """Override a URL value for this instance only. Does not persist.

        The whole configuration is re-resolved, so keys interpolating the
        overridden value (e.g. ``datastore_search`` referencing
        ``version_os``) pick up the change too.
        """
        # DEFAULT-section options are stored unprefixed in the flat config
        key = option if section == "DEFAULT" else f"{section}_{option}"
        key = key.replace(" ", "_")
        self._config = self._config.with_overrides(**{key: value})

    def get(self, section: str, option: str, vars: Mapping[str, str] | None = None) -> str:
        """Get a URL for the given section and option, filling in vars"""
        key = f"{section}_{option}".replace(" ", "_")
        url = self._config[key]
        if vars:
            for k, v in vars.items():
                url = url.replace(f"%({k})s", url_quote(str(v).encode()))
        return url

    def __repr__(self) -> str:
        return f"URLs({self._config!r})"


def v1_urls() -> URLs:
    """URLs instance pointing at the v1 API endpoints.

    Versioned Data Store APIs go back to 1.0.0 and the tailor EPCS API is
    unversioned in v1 (see endpoints.ini history).
    """
    urls = URLs()
    for opt in ("version_os", "version_browse", "version_download", "version_epcs"):
        urls.set("DEFAULT", opt, "1.0.0")
    urls.set("tailor", "epcs", "%(api)s/epcs")
    return urls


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

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:  # type: ignore[ty:invalid-method-override]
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
    def auth(self) -> AuthBase | None:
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

    def __init__(self, urls: URLs | None = None) -> None:
        """Initializes the OAuth2Token, but does not request a token.

        Parameters
        ----------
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
            tokens_file=config.eumdac_home / "tokens",
        )

    def set_credentials(self, creds: Creds):
        """Set the credentials to be used."""
        self.manager = self.manager.set_credentials(creds)
        return self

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
        urls: URLs | None = None,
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
            urls = v1_urls()
        self.urls = urls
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
        return datetime.fromtimestamp(self._expiration, tz=UTC)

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
                    f"Could not get fresh token from server, got {self._access_token}, which expires {datetime.fromtimestamp(self._expiration, tz=UTC)}"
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
            headers=config.headers,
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
            headers=config.headers,
        )
        response.raise_for_status()
        self._expiration = 0
        self._access_token = ""


class AnonymousAccessToken(BaseToken):
    """Token class for anonymous access, provides no authentication parameters."""

    def __init__(self, urls: URLs | None = None):
        """Init the token."""
        self.urls = urls or URLs()

    @property
    def auth(self) -> AuthBase | None:
        """Return None"""
        return None
