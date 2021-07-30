"""Module containing classes to handle the token authentication."""
from collections import namedtuple
import time
from datetime import datetime

from eumidas.endpoints import Endpoints


Credentials = namedtuple('Credentials', ['consumer_key', 'consumer_secret'])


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

    def __init__(self, credentials, cache=True, endpoints=None):
        self.credentials = Credentials(*credentials)
        self.endpoints = endpoints or Endpoints()
        self.cache = cache
        self._update_token_data()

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

    def _update_token_data(self):
        access_token, expiration = self.endpoints.token.request_token(self.credentials)
        self._access_token = access_token
        self._expiration = expiration
