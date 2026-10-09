"""Tests for the flat-key Config with $EUMDAC_* environment overrides."""

import logging

import pytest

from eumdac.config import Config, reset_config

ENDPOINTS_INI = """
    [DEFAULT]
    api = https://api.eumetsat.int
    userp = https://user.eumetsat.int

    [token]
    token = %(api)s/token

    [datastore]
    subscription_endpoint = subscribe.data.eumetsat.int:8883
    download product = %(api)s/data/download
    """

EXPECTED_FLAT_KEYS = {
    "api": "https://api.eumetsat.int",
    "userp": "https://user.eumetsat.int",
    "token_token": "https://api.eumetsat.int/token",
    "datastore_subscription_endpoint": "subscribe.data.eumetsat.int:8883",
    "datastore_download_product": "https://api.eumetsat.int/data/download",
}


@pytest.fixture
def endpoints_file(tmp_path):
    path = tmp_path / "endpoints.ini"
    path.write_text(ENDPOINTS_INI)
    return path


@pytest.fixture
def cfg_factory(monkeypatch, endpoints_file):
    monkeypatch.setenv("EUMDAC_ENDPOINTS", str(endpoints_file))

    def factory(**env: str) -> Config:
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return Config()

    return factory


def test_endpoints_file_flattened_to_keys(cfg_factory):
    cfg = cfg_factory()
    for key, expected in EXPECTED_FLAT_KEYS.items():
        assert cfg[key] == expected
    assert cfg.get("does_not_exist") is None


def test_defaults_available(cfg_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("EUMDAC_HOME", str(tmp_path))  # isolate from real home
    cfg = cfg_factory()
    assert cfg["download_app_max_chunk_download_attempts"] == "5"
    assert cfg["tailor_app_quota_percentage_warning"] == "90"


def test_env_override_of_bare_key(cfg_factory):
    cfg = cfg_factory(EUMDAC_API="http://localhost:8080")
    assert cfg["api"] == "http://localhost:8080"


def test_env_override_of_sectioned_key(cfg_factory):
    cfg = cfg_factory(EUMDAC_DATASTORE_SUBSCRIPTION_ENDPOINT="mqtt://test:1883")
    assert cfg["datastore_subscription_endpoint"] == "mqtt://test:1883"


def test_env_override_wins_over_file_and_default(cfg_factory):
    cfg = cfg_factory(EUMDAC_TAILOR_APP_MAX_RETRIES="10")
    assert cfg["tailor_app_max_retries"] == "10"


def test_interpolation_follows_override(cfg_factory):
    """%(api)s in the ini is resolved against the overridden value."""
    cfg = cfg_factory(EUMDAC_API="http://localhost:8080")
    assert cfg["token_token"] == "http://localhost:8080/token"


def test_space_key_reachable_via_underscores(cfg_factory):
    cfg = cfg_factory(EUMDAC_DATASTORE_DOWNLOAD_PRODUCT="http://x/y")
    assert cfg["datastore_download_product"] == "http://x/y"


def test_attribute_access(cfg_factory):
    cfg = cfg_factory(EUMDAC_TAILOR_APP_MAX_RETRIES="10")
    assert cfg.tailor_app_max_retries == "10"
    assert hasattr(cfg, "tailor_app_max_retries")
    assert not hasattr(cfg, "typo_key")


def test_unknown_key_raises(cfg_factory):
    cfg = cfg_factory(EUMDAC_NOSUCHSECTION_KEY="x")
    with pytest.raises(KeyError):
        cfg["nosuchsection_key"]


def test_unknown_env_var_warns(cfg_factory, caplog):
    with caplog.at_level(logging.WARNING, logger="eumdac"):
        cfg_factory(EUMDAC_NOSUCHSECTION_KEY="x")
    assert any("ignored" in rec.message for rec in caplog.records)


@pytest.mark.parametrize("name", ["EUMDAC_HOME", "EUMDAC_USER", "EUMDAC_PW"])
def test_reserved_vars_are_not_key_overrides(cfg_factory, name):
    """Reserved vars don't act as config keys, but leave the file untouched."""
    cfg = cfg_factory(**{name: "some-value"})
    assert cfg["api"] == "https://api.eumetsat.int"


def test_eumdac_home_relocates_the_config_dir(cfg_factory, tmp_path, monkeypatch):
    """EUMDAC_HOME is functional: it moves the config directory."""
    home = tmp_path / "alt-home"
    monkeypatch.setenv("EUMDAC_HOME", str(home))
    cfg = cfg_factory()
    assert cfg.eumdac_home == home


def test_endpoints_var_selects_the_file(cfg_factory, endpoints_file):
    """EUMDAC_ENDPOINTS is functional: it points at the ini file."""
    cfg = cfg_factory(EUMDAC_ENDPOINTS=str(endpoints_file))
    assert cfg["api"] == "https://api.eumetsat.int"


def test_non_eumdac_env_is_ignored(cfg_factory):
    cfg = cfg_factory(EUMDACC_API="http://wrong")  # wrong prefix
    assert cfg["api"] == "https://api.eumetsat.int"


def test_testing_prefix_is_ignored(cfg_factory):
    cfg = cfg_factory(EUMDAC_TESTING_API="http://wrong")
    assert cfg["api"] == "https://api.eumetsat.int"


def test_lazy_proxy_access(cfg_factory, monkeypatch):
    from eumdac.config import config

    monkeypatch.setenv("EUMDAC_TAILOR_APP_MAX_RETRIES", "10")
    reset_config()
    assert config.tailor_app_max_retries == "10"
    assert config["tailor_app_max_retries"] == "10"
    assert config() is config()
    reset_config()


def test_reset_config_rebuilds(cfg_factory, monkeypatch):
    from eumdac.config import config

    reset_config()
    assert config["tailor_app_max_retries"] == "5"
    monkeypatch.setenv("EUMDAC_TAILOR_APP_MAX_RETRIES", "10")
    reset_config()
    assert config["tailor_app_max_retries"] == "10"
    reset_config()
