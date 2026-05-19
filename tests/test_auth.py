import argparse
import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

from eumdac.auth import AuthError, AuthTokens
from eumdac.cli import auth, get_auth_credentials_from_env


def test_get_auth_credentials_env_nothing_set():
    with mock.patch.dict(os.environ, clear=True):
        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_PW" in str(ctx.value)
        assert "EUMDAC_USER" in str(ctx.value)


def test_get_auth_credentials_env_both_set(monkeypatch):
    with mock.patch.dict(os.environ, clear=True):
        monkeypatch.setenv("EUMDAC_USER", "user")
        monkeypatch.setenv("EUMDAC_PW", "pw")

        username, password = get_auth_credentials_from_env()
        assert username == "user"
        assert password == "pw"


def test_get_auth_credentials_env_user_set(monkeypatch):
    with mock.patch.dict(os.environ, clear=True):
        monkeypatch.setenv("EUMDAC_USER", "user")

        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_PW" in str(ctx.value)


def test_get_auth_credentials_env_pw_set(monkeypatch):
    with mock.patch.dict(os.environ, clear=True):
        monkeypatch.setenv("EUMDAC_PW", "pw")

        with pytest.raises(AuthError) as ctx:
            get_auth_credentials_from_env()
        assert "EUMDAC_USER" in str(ctx.value)


def test_auth_creates_tokens_file(monkeypatch, fs):
    def fake_auth(username, password):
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


#  def test_auth_sh_command_env_exists(monkeypatch, fs):
#  """Test that eumdac auth command with env vars executes without error"""
#  monkeypatch.setenv("EUMDAC_USER", "user")
#  monkeypatch.setenv("EUMDAC_PW", "pw")
#  monkeypatch.setenv("HOME", "/home/testuser")

#  assert not Path("~/.eumdac/tokens").exists()
#  eumdac("auth", "--debug")
#  assert Path("~/.eumdac/tokens").exists()
