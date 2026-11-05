import pytest

from eumdac.errors import EumdacError


def test_urls():
    from configparser import ConfigParser

    from eumdac.local_tailor import (
        all_url_filenames,
        new_url_filename,
        remove_url,
        resolve_url,
    )

    test_url_id = "test"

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
    assert all_url_filenames() == [test_path]

    remove_url(test_url_id)
    assert not test_path.exists()


def test_local_tailor():
    from eumdac.local_tailor import (
        get_api_url,
        get_local_tailor,
        is_online,
        new_local_tailor,
        remove_local_tailor,
    )

    tailor_id = "test"
    # 127.0.0.1:1 refuses instantly; a fake hostname would stall on DNS
    tailor_url = "http://127.0.0.1:1"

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
