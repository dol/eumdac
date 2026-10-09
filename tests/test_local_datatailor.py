import pytest

from eumdac.errors import EumdacError


def test_urls(monkeypatch, tmp_path):
    from configparser import ConfigParser

    from eumdac.local_tailor import (
        all_url_filenames,
        new_url_filename,
        remove_url,
        resolve_url,
    )

    test_url_id = "test"

    def mock_get_url_path():
        return tmp_path

    monkeypatch.setattr("eumdac.local_tailor.url_dir", mock_get_url_path)

    test_path = new_url_filename(test_url_id)
    assert not test_path.exists()
    parser = ConfigParser()
    parser.add_section("tailor")
    parser.set("tailor", "epcs", "https://example.com/api/v1")
    with test_path.open("w") as tf:
        parser.write(tf)

    # the file resolves as a tailor URL
    urls = resolve_url(test_url_id)
    assert urls.get("tailor", "epcs") == "https://example.com/api/v1"

    # appears in listings under the expected name
    assert all_url_filenames() == [tmp_path / "test.ini"]

    remove_url(test_url_id)
    assert not test_path.exists()


def test_local_tailor(monkeypatch, tmp_path):
    from eumdac.local_tailor import (
        get_api_url,
        get_local_tailor,
        is_online,
        new_local_tailor,
        remove_local_tailor,
    )

    tailor_id = "test"
    tailor_url = "http://NON.EXISTANT:40000"

    def mock_get_url_path():
        return tmp_path

    monkeypatch.setattr("eumdac.local_tailor.url_dir", mock_get_url_path)

    tailor_path = new_local_tailor(tailor_id, tailor_url)
    assert tailor_path.exists()

    # creating the same tailor_id works
    new_local_tailor(tailor_id, tailor_url)

    _ = get_local_tailor(tailor_id)

    assert not is_online(tailor_path)
    assert get_api_url(tailor_path).startswith(tailor_url)

    remove_local_tailor(tailor_id)
    # retrieving removed tailor_id fails
    with pytest.raises(EumdacError):
        get_local_tailor(tailor_id)
