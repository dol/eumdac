from datetime import datetime

from eumidas.token import AccessToken
from .base import DataServiceTestCase
from .data import TOKEN_VALUE, CREDENTIALS

import requests


class TestAccessToken(DataServiceTestCase):

    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        str(self.token)

    def test_str_representation(self):
        self.assertEqual(str(self.token), TOKEN_VALUE)

    def test_cache(self):
        token_url = self.token.urls.get('token', 'token')
        self.responses.assert_call_count(token_url, 1)
        # increase the request margin to enforce re-requesting
        self.token.request_margin = 1000
        str(self.token)
        self.responses.assert_call_count(token_url, 2)

    def test_expiration(self):
        now = datetime.now()
        expiration = self.token.expiration
        self.assertIsInstance(expiration, datetime)
        self.assertLess(now, self.token.expiration)

    def test_auth(self):
        request = requests.Request("GET", "some-url")
        self.token.auth(request)
        auth_header = request.headers.get("authorization")
        self.assertEqual(auth_header, f"Bearer {TOKEN_VALUE}")
