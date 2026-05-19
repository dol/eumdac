import argparse
import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

from eumdac.auth import AuthError, AuthTokens
from eumdac.cli import auth, get_auth_credentials_from_env


class TestEnvironmentInteraction:
    def test_get_auth_credentials_env_nothing_set(self):
        with mock.patch.dict(os.environ, clear=True):
            with pytest.raises(AuthError) as ctx:
                get_auth_credentials_from_env()
            assert "EUMDAC_PW" in str(ctx.value)
            assert "EUMDAC_USER" in str(ctx.value)

    def test_get_auth_credentials_env_both_set(self, monkeypatch):
        with mock.patch.dict(os.environ, clear=True):
            monkeypatch.setenv("EUMDAC_USER", "user")
            monkeypatch.setenv("EUMDAC_PW", "pw")

            username, password = get_auth_credentials_from_env()
            assert username == "user"
            assert password == "pw"

    def test_get_auth_credentials_env_user_set(self, monkeypatch):
        with mock.patch.dict(os.environ, clear=True):
            monkeypatch.setenv("EUMDAC_USER", "user")

            with pytest.raises(AuthError) as ctx:
                get_auth_credentials_from_env()
            assert "EUMDAC_PW" in str(ctx.value)

    def test_get_auth_credentials_env_pw_set(self, monkeypatch):
        with mock.patch.dict(os.environ, clear=True):
            monkeypatch.setenv("EUMDAC_PW", "pw")

            with pytest.raises(AuthError) as ctx:
                get_auth_credentials_from_env()
            assert "EUMDAC_USER" in str(ctx.value)

    def test_auth_creates_tokens_file(self, monkeypatch, fs):
        def fake_auth(username, password, _urls):
            return AuthTokens(
                access_token="access",
                refresh_token="refresh",
                token_type="Bearer",
                expires=datetime.now() + timedelta(seconds=86400),
                scope="scope",
            )

        with mock.patch.dict(os.environ, clear=True):
            monkeypatch.setenv("EUMDAC_USER", "user")
            monkeypatch.setenv("EUMDAC_PW", "pw")
            monkeypatch.setenv("HOME", "/home/testuser")

            fs.create_dir(Path("~").expanduser())
            auth(argparse.Namespace(interactive=False), _auth_func=fake_auth)
            tokens_file = Path("~/.eumdac/tokens").expanduser()
            assert tokens_file.exists()
            tokens = AuthTokens.from_file(tokens_file)
            assert tokens.access_token == "access"
            assert tokens.refresh_token == "refresh"
