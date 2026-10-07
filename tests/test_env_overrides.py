"""Tests for $EUMDAC_* environment variable configuration overrides."""

from configparser import ConfigParser

import pytest

from eumdac.config import _RESERVED, apply_env_overrides


@pytest.fixture
def parser() -> ConfigParser:
    """A parser mirroring the shipped endpoints.ini structure."""
    parser = ConfigParser()
    parser.read_string("""
        [DEFAULT]
        api = https://api.eumetsat.int
        userp = https://user.eumetsat.int

        [token]
        token = %(api)s/token

        [datastore]
        subscription_endpoint = subscribe.data.eumetsat.int:8883
        download product = %(api)s/data/download
        """)
    return parser


def test_default_section_override(parser, monkeypatch):
    monkeypatch.setenv("EUMDAC_API", "http://localhost:8080")
    apply_env_overrides(parser)
    assert parser.get("DEFAULT", "api") == "http://localhost:8080"


def test_section_key_override(parser, monkeypatch):
    monkeypatch.setenv("EUMDAC_DATASTORE_SUBSCRIPTION_ENDPOINT", "mqtt://test:1883")
    apply_env_overrides(parser)
    assert parser.get("datastore", "subscription_endpoint") == "mqtt://test:1883"


def test_interpolation_follows_override(parser, monkeypatch):
    """Overriding api propagates through %(api)s interpolation."""
    monkeypatch.setenv("EUMDAC_API", "http://localhost:8080")
    apply_env_overrides(parser)
    assert parser.get("token", "token") == "http://localhost:8080/token"


def test_underscore_matches_space_key(parser, monkeypatch):
    """Keys spelled with spaces in the ini are reachable via underscores."""
    monkeypatch.setenv("EUMDAC_DATASTORE_DOWNLOAD_PRODUCT", "http://x/y")
    apply_env_overrides(parser)
    assert parser.get("datastore", "download product") == "http://x/y"


def test_unknown_section_is_ignored(parser, monkeypatch):
    monkeypatch.setenv("EUMDAC_NOSUCHSECTION_KEY", "x")
    apply_env_overrides(parser)  # must not raise, must not alter parser
    assert not parser.has_section("nosuchsection")


def test_reserved_vars_are_ignored(parser, monkeypatch):
    for name in _RESERVED:
        monkeypatch.setenv(name, "some-value")
    apply_env_overrides(parser)
    assert parser.get("DEFAULT", "api") == "https://api.eumetsat.int"


def test_non_eumdac_env_is_ignored(parser, monkeypatch):
    monkeypatch.setenv("EUMDACC_API", "http://wrong")  # wrong prefix
    apply_env_overrides(parser)
    assert parser.get("DEFAULT", "api") == "https://api.eumetsat.int"


def test_urls_env_override(monkeypatch):
    from eumdac.token import URLs

    monkeypatch.setenv("EUMDAC_API", "http://localhost:8080")
    urls = URLs()
    assert urls.get("token", "token") == "http://localhost:8080/token"
