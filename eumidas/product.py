"""Module containing the Data Store Product class."""
import re
from datetime import datetime
from contextlib import contextmanager
from functools import total_ordering

import requests


@total_ordering
class Product:
    """Product of a Collection in the Data Store

    Attributes:
        datastore: Reference to the Data Store
        download_url: URL to the download endpoint of the Data Store

    Arguments:
        collection_id: Data Store ID of the collection
        product_id: Data Store ID of the product
        datastore: Reference to the Data Store
    """

    _extract_filename = re.compile(r'filename="(.*?)"')

    def __init__(self, collection_id, prdouct_id, datastore):
        self._id = prdouct_id
        self.datastore = datastore
        self.collection = self.datastore.get_collection(collection_id)

        # properties to load on demand
        self._properties = None
        self._geometry = None
        self._entries = None

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self.collection._id}, {self._id})"

    def __eq__(self, other):
        return (self.collection._id, self._id) == (other.collection._id, other._id)

    def __lt__(self, other):
        return (self.collection._id, self._id) < (other.collection._id, other._id)

    def _ensure_properties(self):
        if self._properties is not None:
            return
        url = self.datastore.urls.get(
            "datastore",
            "download product metadata",
            vars={
                "collection_id": self.collection._id,
                "product_id": self._id,
            },
        )
        auth = self.datastore.token.auth
        response = requests.get(url, params={"format": "json"}, auth=auth)
        response.raise_for_status()
        geometry = response.json()["geometry"]
        properties = response.json()["properties"]
        properties.pop("parentIdentifier")
        properties.pop("links", None)

        self._geometry = geometry
        self._properties = properties

    def _load_sip_entries(self):
        url = self.datastore.urls.get(
            "datastore",
            "browse product",
            vars={
                "collection_id": self.collection._id,
                "product_id": self._id,
            },
        )
        auth = self.datastore.token.auth
        response = requests.get(url, params={"format": "json"}, auth=auth)
        response.raise_for_status()
        properties = response.json()["properties"]
        links = properties.pop("links")
        self._entries = [link["title"] for link in links["sip-entries"]]

    @property
    def sensing_start(self):
        """Sensing start date"""
        self._ensure_properties()
        sensing_start, sensing_end = self._properties["date"].split("/")
        return datetime.fromisoformat(sensing_start[:26])

    @property
    def sensing_end(self):
        """Sensing end date"""
        self._ensure_properties()
        sensing_start, sensing_end = self._properties["date"].split("/")
        return datetime.fromisoformat(sensing_end[:26])

    @property
    def satellite(self):
        """Platform or Mission related to the product"""
        self._ensure_properties()
        satellites = [
            acquisition["platform"]["platformShortName"]
            for acquisition in self._properties["acquisitionInformation"]
        ]
        return ", ".join(satellites)

    @property
    def instrument(self):
        """Instrument related to the product"""
        self._ensure_properties()
        instruments = [
            acquisition["instrument"]["instrumentShortName"]
            for acquisition in self._properties["acquisitionInformation"]
        ]
        return ", ".join(instruments)

    @property
    def size(self):
        """Size of the product"""
        self._ensure_properties()
        return self._properties["productInformation"]["size"]

    @property
    def metadata(self):
        """Product metadata"""
        self._ensure_properties()
        return {
            "geometry": self._geometry.copy(),
            "properties": self._properties.copy()
        }

    @property
    def entries(self):
        """Files inside the product"""
        if self._entries is None:
            self._load_sip_entries()
        return tuple(self._entries)

    @contextmanager
    def open(self, entry=None):
        """Opens a stream to download the product content.

        Note:
            A Data Store product refers to a zip archive containing the data.

        Arguments:
            entry (optional): specific file inside the product
        """
        url = self.datastore.urls.get(
            "datastore",
            "download product",
            vars={
                "collection_id": self.collection._id,
                "product_id": self._id,
            },
        )
        auth = self.datastore.token.auth
        params = None
        if entry is not None:
            url += "/entry"
            params = {"name": entry}
        with requests.get(url, auth=auth, params=params, stream=True) as response:
            response.raise_for_status()
            filename = self._extract_filename.search(response.headers["Content-Disposition"]).group(
                1
            )
            response.raw.name = filename
            response.raw.decode_content = True
            yield response.raw
