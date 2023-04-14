from pathlib import Path

from eumdac.config import get_url_path
from eumdac.datatailor import DataTailor
from eumdac.errors import EumdacError
from eumdac.token import AnonymousAccessToken, URLs

import sys

if sys.version_info < (3, 9):
    from typing import Iterable
else:
    from collections.abc import Iterable


def get_urls(filepath: Path) -> URLs:
    return URLs(str(filepath))


def all_url_filenames(prefix: str = "") -> Iterable[Path]:
    url_dir = get_url_path()
    glob = "*.ini"
    if len(prefix) > 0:
        glob = f"{prefix}#*.ini"
    return sorted(url_dir.glob(glob))


def new_url_filename(name: str) -> Path:
    all_filenames = list(all_url_filenames())

    if name not in [p.stem for p in all_filenames]:
        return get_url_path() / Path(f"{name}.ini")
    else:
        raise EumdacError(f"Configuration with name {name} already exists.")


def remove_url(url_name: str):
    p = get_url_path() / Path(f"{url_name}.ini")
    if p.exists():
        p.unlink()


def resolve_url(url_name: str) -> URLs:
    p = get_url_path() / Path(f"{url_name}.ini")
    if p.exists():
        return URLs(p)
    else:
        raise EumdacError(f"{url_name} not found at {str(p)}.")


def get_local_tailor(tailor_id: str) -> DataTailor:
    url = resolve_url(tailor_id)
    token = AnonymousAccessToken(urls=url)
    return DataTailor(token)


def new_local_tailor(tailor_id: str, tailor_url: str) -> Path:
    filepath = new_url_filename(tailor_id)
    with filepath.open("w") as f:
        new_url = URLs()
        new_url.set("tailor", "epcs", f"{tailor_url}/api/v1")
        new_url.write(f)
    return filepath


def remove_local_tailor(tailor_id: str) -> None:
    remove_url(tailor_id)


def is_online(filepath: Path) -> bool:
    try:
        dt = get_local_tailor(filepath)
        _ = dt.info
        return True
    except Exception:
        return False


def get_api_url(filepath: Path) -> str:
    urls = get_urls(filepath)
    return urls.get("tailor", "epcs")
