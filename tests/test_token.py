from datetime import datetime

from eumidas.token import AccessToken
from .base import DataServiceTestCase
from .data import TOKEN_VALUE, CREDENTIALS


class TestAccessToken(DataServiceTestCase):

    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)

    def test_str_representation(self):
        self.assertEqual(str(self.token), TOKEN_VALUE)

    def test_cache(self):
        token_url = self.token.endpoints.urls.get('token', 'token')
        self.responses.assert_call_count(token_url, 1)
        str(self.token)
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
