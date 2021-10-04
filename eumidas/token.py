"""Module containing classes to handle the token authentication."""
import time
from typing import NamedTuple
from datetime import datetime
from configparser import ConfigParser
from pkg_resources import resource_filename
from urllib.parse import quote as url_quote

import requests
from requests.auth import AuthBase, HTTPBasicAuth


class URLs(ConfigParser):
    def __init__(self, inifile=None):
        super().__init__()
        self.read(inifile or resource_filename('eumidas', 'endpoints.ini'))

    def get(self, *args, **kwargs):
        if kwargs.get("vars") is not None:
            variables = kwargs["vars"]
            kwargs["vars"] = {
                k: url_quote(v).replace('%', '%%')
                for k, v in variables.items()
            }
        return super().get(*args, **kwargs)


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
    def __init__(self, token):
        self.token = token

    def __call__(self, request):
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
    request_margin = 15  # seconds
    _expiration = 0
    _access_token = ""

    def __init__(self, credentials, cache=True, urls=None):
        self.credentials = Credentials(*credentials)
        self.urls = urls or URLs()
        self.cache = cache

    def __str__(self):
        return self.access_token

    @property
    def expiration(self):
        """Expiration of the current token string"""
        return datetime.fromtimestamp(self._expiration)

    @property
    def access_token(self):
        """Token string"""
        expires_in = self._expiration - time.time()
        if not self.cache or expires_in < self.request_margin:
            self._update_token_data()
        return self._access_token

    @property
    def auth(self):
        return HTTPBearerAuth(self.access_token)

    def _update_token_data(self):
        auth = HTTPBasicAuth(*self.credentials)
        now = time.time()
        response = requests.post(
            self.urls.get('token', 'token'),
            auth=auth,
            data={'grant_type': 'client_credentials'}
        )
        response.raise_for_status()
        token_data = response.json()
        self._expiration = now + token_data["expires_in"]
        self._access_token = token_data["access_token"]
