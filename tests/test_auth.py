import argparse
import os
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest
from requests.exceptions import HTTPError

from eumdac.auth import (
    AuthError,
    AuthTokens,
    Creds,
    NoCredentialsProvidedError,
    OAuth2TokenManager,
)
from eumdac.cli import auth, get_auth_credentials_from_env
from eumdac.cli_helpers import get_datastore, get_datatailor
from eumdac.logging import init_logger
from eumdac.token import AnonymousAccessToken

init_logger("DEBUG")


class TestEnvironmentInteraction:
    # NOTE: use monkeypatch only -- mixing mock.patch.dict(clear=True) with
    # monkeypatch.setenv makes monkeypatch restore the pre-clear state, so the
    # wipe of HOME/EUMDAC_* becomes permanent for the rest of the session.

    def test_get_auth_credentials_env_nothing_set(self, monkeypatch):
        monkeypatch.delenv("EUMDAC_USER", raising=False)
        monkeypatch.delenv("EUMDAC_PW", raising=False)
        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_PW" in str(ctx.value)
        assert "EUMDAC_USER" in str(ctx.value)

    def test_get_auth_credentials_env_both_set(self, monkeypatch):
        monkeypatch.setenv("EUMDAC_USER", "user")
        monkeypatch.setenv("EUMDAC_PW", "pw")

        username, password = get_auth_credentials_from_env()
        assert username == "user"
        assert password == "pw"

    def test_get_auth_credentials_env_user_set(self, monkeypatch):
        monkeypatch.delenv("EUMDAC_PW", raising=False)
        monkeypatch.setenv("EUMDAC_USER", "user")

        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_PW" in str(ctx.value)

    def test_get_auth_credentials_env_pw_set(self, monkeypatch):
        monkeypatch.delenv("EUMDAC_USER", raising=False)
        monkeypatch.setenv("EUMDAC_PW", "pw")

        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_USER" in str(ctx.value)


class TestStoredTokenFallback:
    """When env credentials are missing, the stored token must be validated eagerly."""

    @pytest.fixture
    def no_env_creds(self, monkeypatch):
        monkeypatch.delenv("EUMDAC_USER", raising=False)
        monkeypatch.delenv("EUMDAC_PW", raising=False)

    @staticmethod
    def _args():
        return argparse.Namespace(test=False, v1=False, local_tailor=None)

    @staticmethod
    def _token_mock(tokens_file_exists: bool, update_error: Exception | None = None):
        token = mock.MagicMock()
        token.manager.tokens_file.exists.return_value = tokens_file_exists
        if update_error is not None:
            token.manager.update_token.side_effect = update_error
        return token

    def test_expired_token_without_credentials_signals_user(self, no_env_creds, monkeypatch):
        token = self._token_mock(
            tokens_file_exists=True,
            update_error=NoCredentialsProvidedError("No credentials provided"),
        )
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        with pytest.raises(AuthError) as ctx:
            get_datastore(self._args())
        message = str(ctx.value)
        assert "expired" in message
        assert "EUMDAC_USER" in message and "EUMDAC_PW" in message
        assert "eumdac auth --interactive" in message

    def test_expired_token_without_credentials_signals_user_for_datatailor(
        self, no_env_creds, monkeypatch
    ):
        token = self._token_mock(
            tokens_file_exists=True,
            update_error=NoCredentialsProvidedError("No credentials provided"),
        )
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        with pytest.raises(AuthError) as ctx:
            get_datatailor(self._args())
        assert "expired" in str(ctx.value)

    def test_valid_stored_token_is_used_without_credentials(self, no_env_creds, monkeypatch):
        token = self._token_mock(tokens_file_exists=True)
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        datastore = get_datastore(self._args())
        assert datastore.token is token
        token.manager.update_token.assert_called_once()

    def test_missing_token_file_falls_back_to_anonymous(self, no_env_creds, monkeypatch):
        token = self._token_mock(tokens_file_exists=False)
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        datastore = get_datastore(self._args(), anonymous_allowed=True)
        assert isinstance(datastore.token, AnonymousAccessToken)

    def test_expired_token_falls_back_to_anonymous_when_allowed(self, no_env_creds, monkeypatch):
        token = self._token_mock(
            tokens_file_exists=True,
            update_error=NoCredentialsProvidedError("No credentials provided"),
        )
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        datastore = get_datastore(self._args(), anonymous_allowed=True)
        assert isinstance(datastore.token, AnonymousAccessToken)

    def test_missing_token_file_without_anonymous_raises(self, no_env_creds, monkeypatch):
        token = self._token_mock(tokens_file_exists=False)
        monkeypatch.setattr("eumdac.cli_helpers.OAuth2Token", lambda: token)

        with pytest.raises(AuthError) as ctx:
            get_datastore(self._args())
        assert "EUMDAC_USER" in str(ctx.value)

    def test_auth_creates_tokens_file(self, monkeypatch, fs):
        class FakeClient:
            def authenticate_with_credentials(self, _creds):
                return AuthTokens(
                    access_token="access-token-from-credentials",
                    refresh_token="refresh-token-from-credentials",
                    token_type="Bearer",
                    expires=datetime.min,
                    scope="openid profile email",
                )

        monkeypatch.setenv("EUMDAC_USER", "user")
        monkeypatch.setenv("EUMDAC_PW", "pw")
        monkeypatch.setenv("HOME", "/home/testuser")
        # exercise the Path.home() fallback rather than the EUMDAC_HOME override
        monkeypatch.delenv("EUMDAC_HOME", raising=False)

        fs.create_dir(Path("~/.eumdac").expanduser())
        assert Path("~/.eumdac").expanduser().exists()
        auth(argparse.Namespace(interactive=False), _client=FakeClient())
        tokens_file = Path("~/.eumdac/tokens").expanduser()
        assert tokens_file.exists()
        tokens = AuthTokens.from_file(tokens_file)
        assert tokens.access_token == "access-token-from-credentials"
        assert tokens.refresh_token == "refresh-token-from-credentials"


class TestTokenManager:
    fake_tokens = AuthTokens(
        access_token="refreshed-access-token",
        refresh_token="refreshed-refresh-token",
        token_type="Bearer",
        expires=datetime.now(tz=UTC) + timedelta(minutes=1),
        scope="openid profile email",
    )

    class ClientSpy:
        def __init__(self):
            self.calls = defaultdict(lambda: 0)
            self.refresh_tokens = []

        def authenticate_with_credentials(self, _creds):
            self.calls["authenticate_with_credentials"] += 1
            return TestTokenManager.fake_tokens

        def authenticate_with_refresh_token(self, refresh_token):
            self.calls["authenticate_with_refresh_token"] += 1
            self.refresh_tokens.append(refresh_token)
            return TestTokenManager.fake_tokens

    def test_tries_to_use_uname_and_pw_if_no_tokens_file(self, fs):
        client_spy = self.ClientSpy()
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens").set_credentials(
            Creds("user", "pass")
        )
        uut.update_token()
        assert client_spy.calls["authenticate_with_credentials"] == 1

    def test_errors_out_if_no_tokens_file_and_no_uname_and_pw(self, fs):
        client_spy = self.ClientSpy()
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens")
        with pytest.raises(NoCredentialsProvidedError):
            uut.update_token()

    def test_does_not_error_out_if_tokens_file_exists_and_no_uname_and_pw(self, fs):
        client_spy = self.ClientSpy()
        self.fake_tokens.to_file("/tokens")
        OAuth2TokenManager(client=client_spy, tokens_file="/tokens")

    def test_tries_to_renew_on_invalid_token_file(self, fs):
        client_spy = self.ClientSpy()
        with Path("/tokens").open("w") as f:
            f.write("bogus")
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens").set_credentials(
            Creds(user="-", pw="-")
        )
        uut.update_token()
        assert client_spy.calls["authenticate_with_credentials"] == 1

    def test_tries_to_renew_on_invalid_token_file_valid_json(self, fs):
        client_spy = self.ClientSpy()
        with Path("/tokens").open("w") as f:
            f.write("{}")
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens").set_credentials(
            Creds(user="-", pw="-")
        )
        uut.update_token()
        assert client_spy.calls["authenticate_with_credentials"] == 1

    def test_tries_to_renew_on_invalid_token_file_but_errors_out_with_no_credentials(self, fs):
        client_spy = self.ClientSpy()
        with Path("/tokens").open("w") as f:
            f.write("bogus")
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens")
        with pytest.raises(NoCredentialsProvidedError):
            uut.update_token()

    def test_tries_to_use_refresh_token_when_access_is_expired(self, fs):
        client_spy = self.ClientSpy()
        self.fake_tokens.to_file("/tokens")
        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens")
        uut.update_token()
        assert client_spy.calls["authenticate_with_refresh_token"] == 1
        assert client_spy.refresh_tokens == ["refreshed-refresh-token"]

    def test_obtains_new_token_using_refresh_token_when_expiry_comes_close(self, fs):
        client_spy = self.ClientSpy()
        token_expiring_soon = AuthTokens(
            access_token="soon-to-expire-access-token",
            refresh_token="refresh-token-for-expiring-token",
            token_type="Bearer",
            expires=datetime.now(tz=UTC) + timedelta(minutes=5),
            scope="openid profile email",
        )
        token_expiring_soon.to_file("/tokens")

        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens")
        refreshed_token = uut.update_token()

        assert client_spy.calls["authenticate_with_refresh_token"] == 1
        assert client_spy.refresh_tokens == ["refresh-token-for-expiring-token"]
        assert client_spy.calls["authenticate_with_credentials"] == 0
        assert refreshed_token == self.fake_tokens

    def test_force_refresh_renews_a_valid_token(self, fs):
        client_spy = self.ClientSpy()
        valid_token = AuthTokens(
            access_token="valid-access-token",
            refresh_token="refresh-token-for-valid-token",
            token_type="Bearer",
            expires=datetime.now(tz=UTC) + timedelta(hours=1),
            scope="openid profile email",
        )
        valid_token.to_file("/tokens")

        uut = OAuth2TokenManager(client=client_spy, tokens_file="/tokens")
        refreshed_token = uut.update_token(force_refresh=True)

        assert client_spy.calls["authenticate_with_refresh_token"] == 1
        assert client_spy.refresh_tokens == ["refresh-token-for-valid-token"]
        assert client_spy.calls["authenticate_with_credentials"] == 0
        assert refreshed_token == self.fake_tokens

    class FakeClient401:
        def __init__(self):
            self.calls = defaultdict(lambda: 0)

        def authenticate_with_refresh_token(self, _):
            self.calls["authenticate_with_refresh_token"] += 1
            response = mock.Mock()
            response.status_code = 401
            response.reason = "Unauthorized"
            response.url = "https://api.example.com/auth"

            error = HTTPError(
                "401 Client Error: Unauthorized for url: https://api.example.com/auth"
            )
            error.response = response
            raise error

        def authenticate_with_credentials(self, _creds):
            self.calls["authenticate_with_credentials"] += 1
            return TestTokenManager.fake_tokens

    def test_tries_to_use_user_and_pw_if_refresh_token_is_expired(self, fs):
        """
        Response received when using an expired refresh token:
        status: 401
        error: "Unauthorized"
        path: "/cas/oauth2.0/accessToken"
        """
        client_refresh_401 = self.FakeClient401()
        self.fake_tokens.to_file("/tokens")
        uut = OAuth2TokenManager(
            client=client_refresh_401,
            tokens_file="/tokens",
        ).set_credentials(Creds(user="-", pw="-"))
        uut.update_token(force_refresh=True)
        assert client_refresh_401.calls["authenticate_with_refresh_token"] == 1
        assert client_refresh_401.calls["authenticate_with_credentials"] == 1

    def test_lock_file_exists_will_cause_wait(self, fs):
        Path("/tokens.lock").touch()
        uut = OAuth2TokenManager(
            client=mock.MagicMock(),
            tokens_file="/tokens",
        ).set_credentials(Creds(user="-", pw="-"))
        uut._wait_for_tokens = mock.MagicMock()
        uut.update_token()
        uut._wait_for_tokens.assert_called_once()

    def test_lock_file_exists_but_is_too_old_will_delete_and_retry(self, fs):
        lock_file = Path("/tokens.lock")
        lock_file.touch()
        some_time_ago = time.time() - 20
        os.utime(lock_file, (some_time_ago, some_time_ago))
        uut = OAuth2TokenManager(
            client=mock.MagicMock(),
            tokens_file="/tokens",
            _wait_for_tokens_timeout=timedelta(seconds=0.01),
            _wait_for_tokens_check_freq=timedelta(seconds=0.01),
        ).set_credentials(Creds(user="-", pw="-"))
        uut.update_token()
        assert not Path("/tokens.lock").exists()
