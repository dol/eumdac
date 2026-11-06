"""Tests for the --v1 flag: v1 auth must select v1 API endpoints."""

import argparse

import pytest

from eumdac.auth import Creds
from eumdac.cli_helpers import get_datastore, get_datatailor
from eumdac.token import AccessToken, OAuth2Token, URLs, v1_urls


@pytest.fixture
def creds(monkeypatch):
    """Stub out credential loading so the tests are hermetic."""
    monkeypatch.setattr("eumdac.cli_helpers.load_credentials", lambda: ("key", "secret"))
    monkeypatch.setattr(
        "eumdac.cli_helpers.get_auth_credentials_from_env",
        lambda emit_warning=True: Creds(user="user", pw="password"),
    )
    return Creds(user="user", pw="password")


def make_args(**overrides):
    defaults = {"test": False, "v1": False, "local_tailor": None}
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


V1_ENDPOINTS = {
    ("datastore", "search"): "https://api.eumetsat.int/data/search-products/1.0.0/os",
    ("datastore", "search options"): "https://api.eumetsat.int/data/search-products/1.0.0/osdd",
    ("datastore", "browse"): "https://api.eumetsat.int/data/browse/1.0.0",
    ("datastore", "download"): "https://api.eumetsat.int/data/download/1.0.0",
    ("tailor", "epcs"): "https://api.eumetsat.int/epcs",
    ("tailor", "chains"): "https://api.eumetsat.int/epcs/chains",
    ("tailor", "quicklooks"): "https://api.eumetsat.int/epcs/quicklooks",
}

V2_ENDPOINTS = {
    ("datastore", "search"): "https://api.eumetsat.int/data/search-products/2.0.0/os",
    ("datastore", "search options"): "https://api.eumetsat.int/data/search-products/2.0.0/osdd",
    ("datastore", "browse"): "https://api.eumetsat.int/data/browse/2.0.0",
    ("datastore", "download"): "https://api.eumetsat.int/data/download/2.0.0",
    ("tailor", "epcs"): "https://api.eumetsat.int/epcs/2.0.0",
    ("tailor", "chains"): "https://api.eumetsat.int/epcs/2.0.0/chains",
    ("tailor", "quicklooks"): "https://api.eumetsat.int/epcs/2.0.0/quicklooks",
}


def test_v1_urls_points_at_v1_endpoints():
    urls = v1_urls()
    for (section, option), expected in V1_ENDPOINTS.items():
        assert urls.get(section, option) == expected


def test_default_urls_are_v2():
    urls = URLs()
    for (section, option), expected in V2_ENDPOINTS.items():
        assert urls.get(section, option) == expected


def test_access_token_defaults_to_v1_endpoints():
    token = AccessToken(("key", "secret"))
    for (section, option), expected in V1_ENDPOINTS.items():
        assert token.urls.get(section, option) == expected


def test_get_datastore_v1_uses_access_token_and_v1_endpoints(creds):
    datastore = get_datastore(make_args(v1=True))
    assert isinstance(datastore.token, AccessToken)
    for (section, option), expected in V1_ENDPOINTS.items():
        assert datastore.urls.get(section, option) == expected


def test_get_datatailor_v1_uses_access_token_and_v1_endpoints(creds):
    datatailor = get_datatailor(make_args(v1=True))
    assert isinstance(datatailor.token, AccessToken)
    for (section, option), expected in V1_ENDPOINTS.items():
        assert datatailor.urls.get(section, option) == expected


def test_get_datastore_v2_uses_oauth2_token_and_v2_endpoints(creds):
    datastore = get_datastore(make_args(v1=False))
    assert isinstance(datastore.token, OAuth2Token)
    for (section, option), expected in V2_ENDPOINTS.items():
        assert datastore.urls.get(section, option) == expected


def test_get_datatailor_v2_uses_oauth2_token_and_v2_endpoints(creds):
    datatailor = get_datatailor(make_args(v1=False))
    assert isinstance(datatailor.token, OAuth2Token)
    for (section, option), expected in V2_ENDPOINTS.items():
        assert datatailor.urls.get(section, option) == expected


def test_urls_set_re_resolves_dependent_keys():
    """Overriding a version key must update every key interpolating it."""
    urls = URLs()
    urls.set("DEFAULT", "version_os", "9.9.9")
    assert (
        urls.get("datastore", "search") == "https://api.eumetsat.int/data/search-products/9.9.9/os"
    )
    assert (
        urls.get("datastore", "search options")
        == "https://api.eumetsat.int/data/search-products/9.9.9/osdd"
    )
    # unrelated keys are untouched
    assert urls.get("datastore", "browse") == "https://api.eumetsat.int/data/browse/2.0.0"


def test_urls_set_unknown_key_raises():
    urls = URLs()
    with pytest.raises(KeyError):
        urls.set("datastore", "no_such_option", "x")


def test_urls_set_does_not_leak_between_instances():
    v1 = v1_urls()
    v2 = URLs()
    assert v1.get("datastore", "search") != v2.get("datastore", "search")
