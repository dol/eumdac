import unittest
import time
from datetime import datetime

import pytest

from eumdac.token import AccessToken
from .base import DataServiceTestCase, INTEGRATION_TESTING

import requests


class TestAccessToken(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(self.credentials)

    @pytest.mark.skip(reason="token service state dependant integration+unit test, weird to test")
    def test_str_representation(self):
        self.assertEqual(str(self.token), self.token.access_token)

    @pytest.mark.skip(reason="token service state dependant integration+unit test, weird to test")
    def test_cache(self):
        self.token = AccessToken(self.credentials, validity=86400)
        token_url = self.token.urls.get("token", "token")
        # check lazy loading        
        str(self.token)
        str(self.token)
        str(self.token)
        str(self.token)
        # Token shall only be called twice (invalidate old one, request new one)
        self.requests_mock.assert_call_count(token_url, 2)

    @pytest.mark.skip(reason="token service state dependant integration+unit test, weird to test")
    def test_revoke_not_expired(self):
        token_url = self.token.urls.get("token", "token")
        revoke_url = self.token.urls.get("token", "revoke")
        self.token = AccessToken(self.credentials)
        str(self.token)
        str(self.token)
        # revoke old token (1 request + 1 revoke)
        self.requests_mock.assert_call_count(revoke_url, 1)
        # token cached, only 1 request (+ the 1 from the revoke)
        self.requests_mock.assert_call_count(token_url, 2)

    @pytest.mark.skip(reason="token service state dependant integration+unit test, weird to test")
    def test_revoke_expired(self):
        token_url = self.token.urls.get("token", "token")
        revoke_url = self.token.urls.get("token", "revoke")
        self.token = AccessToken(self.credentials, validity=17)
        str(self.token)
        # increase the request margin to enforce re-requesting
        self.token.request_margin = 100000
        str(self.token)
        # token revoked
        self.requests_mock.assert_call_count(revoke_url, 3)
        # new token requested
        self.requests_mock.assert_call_count(token_url, 4)

    def test_properties(self):
        now = datetime.now()
        access_token = self.token.access_token
        expiration = self.token.expiration
        self.assertIsInstance(access_token, str)
        self.assertIsInstance(expiration, datetime)
        self.assertLessEqual(now, self.token.expiration)

    @unittest.skipIf(INTEGRATION_TESTING, "Check against changing value!")
    def test_auth(self):
        mock_token = "1f29ecb3-5973-35d5-a7e6-ec3348c9c49a"
        self.token._access_token = mock_token
        self.token._expiration = time.time() + 1000
        request = requests.Request("GET", "some-url")
        self.token.auth(request)
        auth_header = request.headers.get("authorization")
        self.assertEqual(auth_header, f"Bearer {mock_token}")
