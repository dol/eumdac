"""Package metadata, sourced from pyproject.toml via installed package metadata."""

from importlib.metadata import metadata, version

_metadata = metadata("eumdac")

__version__ = version("eumdac")
__title__ = _metadata["Name"]
__description__ = _metadata["Summary"]
__author_email__ = _metadata["Author-email"]
__author__ = _metadata["Author-email"].rsplit(" <", 1)[0]
__license__ = _metadata["License-Expression"] or _metadata["License"]
__url__ = (_metadata.get_all("Project-URL") or []).pop(0).split(", ", 1)[1]
