"""
## EUMDAC Library

EUMDAC is a Python library that simplifies access to the EUMETSAT Data Access Services.

## Classes
The main classes are:
- AccessToken - manages authentication, provides tokens to other classes
- DataStore - interfaces with EUMETSAT Data Store for accessing collections and performing searches
  - Collection - a Data Store collection of products, providing its metadata and allowing searching for products
  - Product - a Data Store product, providing its metadata and allowing downloading it (or some of its contents)
- DataTailor - interfaces with EUMETSAT Data Tailor Webservice for customising Data Store products

## Basic DataStore usage

   >>> from eumdac.token import AccessToken
   >>> from eumdac.datastore import DataStore
   >>> consumer_key = 'my-consumer-key'
   >>> consumer_secret = 'my-consumer-secret'
   >>> credentials = (consumer_key, consumer_secret)
   >>> token = AccessToken(credentials)
   >>> datastore = DataStore(token)
   >>> for collection in datastore.collections:
   ...     print(f"{collection} - {collection.title}")
   ...
   EO:EUM:DAT:MSG:HRSEVIRI - High Rate SEVIRI Level 1.5 Image Data - MSG - 0 degree
   EO:EUM:DAT:MSG:MSG15-RSS - Rapid Scan High Rate SEVIRI Level 1.5 Image Data - MSG
   EO:EUM:DAT:0080 - MVIRI Level 1.5 Climate Data Record - MFG - 0 degree
   EO:EUM:DAT:MSG:RSS-CLM - Rapid Scan Cloud Mask - MSG
   EO:EUM:DAT:0081 - MVIRI Level 1.5 Climate Data Record - MFG - 57 degree
   ...

## Copyright & License
© EUMETSAT 2024, MIT License

## Support
For all queries on this software package, please contact [ops@eumetsat.int](mailto:ops@eumetsat.int)


"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import metadata as _package_metadata
from importlib.metadata import version as _package_version

from .datastore import DataStore
from .datatailor import DataTailor
from .token import AccessToken

try:
    _metadata = _package_metadata("eumdac")
    __version__ = _package_version("eumdac")
except PackageNotFoundError:  # running from uninstalled source tree
    _metadata = None
    __version__ = "0.0.0.dev0"

if _metadata is not None:
    __title__ = _metadata["Name"]
    __description__ = _metadata["Summary"]
    __author_email__ = _metadata["Author-email"]
    __license__ = _metadata["License"]
    __url__ = _metadata.get_all("Project-URL")[0].split(", ", 1)[1]
    __author__ = _metadata["Author-email"].rsplit(" <", 1)[0]
else:
    # Defaults
    __title__ = "eumdac"
    __description__ = "EUMETSAT Data Access Client"
    __author_email__ = "ops@eumetsat.int"
    __license__ = "MIT"
    __url__ = "https://gitlab.eumetsat.int/eumetlab/data-services/eumdac"
    __author__ = "EUMETSAT"

__all__ = [
    "__author__",
    "__author_email__",
    "__description__",
    "__license__",
    "__title__",
    "__url__",
    "__version__",
    "DataStore",
    "DataTailor",
    "AccessToken",
]
