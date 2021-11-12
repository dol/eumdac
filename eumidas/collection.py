"""Module containing the Data Store Collection class."""
import re
import collections.abc
from functools import total_ordering
from xml.etree import ElementTree

import requests


class SearchResults(collections.abc.Collection):
    _items_per_page = 100

    def __init__(self, collection, query):
        self.collection = collection
        self.query = query
        self._total_results = None
        self._search_options = None

    def __contains__(self, product):
        # if this is used more often, maybe better implement a bisection
        # on page loading to find the product
        for item in self.__iter__():
            if product == item:
                return True
        return False

    def __iter__(self):
        params = self._get_request_params()
        with requests.Session() as session:
            page_json = self._load_page(params, session=session)
            self._total_results = page_json["properties"]["totalResults"]
            yield from self._yield_products(page_json)
            for start_index in range(
                self._items_per_page, self._total_results, self._items_per_page
            ):
                params["si"] = start_index
                page_json = self._load_page(params, session=session)
                yield from self._yield_products(page_json)

    def __len__(self):
        return self.total_results

    def __repr__(self):
        return f"{self.__class__}({self.collection}, {self.query})"

    @property
    def total_results(self):
        if self._total_results is None:
            params = self._get_request_params()
            params["c"] = 0
            page_json = self._load_page(params)
            self._total_results = page_json["properties"]["totalResults"]
        return self._total_results

    @property
    def query(self):
        return self._query.copy()

    @query.setter
    def query(self, query):
        valid_keys = set(self.collection.search_options)
        new_keys = set(query)
        diff = new_keys.difference(valid_keys)
        if diff:
            raise ValueError(f"invalid search options {diff}")
        self._query = {key: query.get(key) for key in valid_keys}

    def first(self):
        params = self._get_request_params()
        params["c"] = 1
        page_json = self._load_page(params)
        self._total_results = page_json["properties"]["totalResults"]
        if self._total_results == 0:
            return None
        return next(self._yield_products(page_json))

    def update_query(self, query):
        new_query = {**self._query, **query}
        return SearchResults(self.collection, new_query)

    def _load_page(self, params, session=None):
        auth = self.collection.datastore.token.auth
        url = self.collection.datastore.urls.get("datastore", "search")
        session = session or requests
        response = session.get(url, params=params, auth=auth)
        response.raise_for_status()
        return response.json()

    def _yield_products(self, page_json):
        collection_id = str(self.collection)
        for feature in page_json["features"]:
            product_id = feature["id"]
            product = self.collection.datastore.get_product(collection_id, product_id)
            yield product

    def _get_request_params(self):
        return {
            "format": "json",
            "pi": str(self.collection),
            "si": 0,
            "c": self._items_per_page,
            **{key: value for key, value in self._query.items() if value is not None},
        }


@total_ordering
class Collection:
    """Collection in the Data Store

    Attributes:
        datastore: Reference to the Data Store

    Arguments:
        collection_id: Data Store ID of the collection
        datastore: Reference to the Data Store
    """

    # Title and abstract come with squences of whitespace in the text.
    # We use this regex to substitue them with a normal space.
    _whitespaces = re.compile(r"\s+")
    _search_results_per_page = 100

    def __init__(self, collection_id, datastore):
        self._id = collection_id
        self.datastore = datastore

        # properties to load on demand
        self._geometry = None
        self._properties = None
        self._search_options = None

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    def __eq__(self, other):
        return self._id == other._id

    def __lt__(self, other):
        return self._id < other._id

    def _ensure_properties(self):
        if self._properties is not None:
            return
        url = self.datastore.urls.get(
            "datastore", "browse collection", vars={"collection_id": self._id}
        )
        auth = self.datastore.token.auth
        response = requests.get(url, params={"format": "json"}, auth=auth)
        response.raise_for_status()
        geometry = response.json()["collection"]["geometry"]
        properties = response.json()["collection"]["properties"]
        properties.pop("links")
        self._geometry = geometry
        self._properties = properties
        self._properties["title"] = self._whitespaces.sub(" ", properties["title"])
        self._properties["abstract"] = self._whitespaces.sub(" ", properties["abstract"])

    @property
    def abstract(self):
        """Detailed description of the collection products"""
        self._ensure_properties()
        return self._properties["abstract"]

    @property
    def title(self):
        """Collection title"""
        self._ensure_properties()
        return self._properties["title"]

    @property
    def metadata(self):
        """Collection metadata"""
        self._ensure_properties()
        return {
            "geometry": self._geometry.copy(),
            "properties": self._properties.copy()
        }

    def search(self, dtstart=None, dtend=None, **other):
        """Product search inside the collection

        Arguments:
            dtstart (optional): temporal start
            dtend (optional): temporal end

        Note:
            other search parameters may exist depending on the collection
            they are listed in the search result objects query attribute.
        """
        if hasattr(dtstart, "isoformat"):
            dtstart = dtstart.isoformat()
        if hasattr(dtend, "isoformat"):
            dtend = dtend.isoformat()
        query = dict(dtstart=dtstart, dtend=dtend, **other)
        return SearchResults(self, query)

    @property
    def search_options(self):
        # self._search_options = ["dtstart", "dtend"]
        if self._search_options is None:
            # load remote options
            # this lines may change when the new version of DT offers
            # a way to load collection specific options
            url = self.datastore.urls.get("datastore", "search")
            auth = self.datastore.token.auth
            response = requests.get(url, auth=auth)
            response.raise_for_status()
            root = ElementTree.fromstring(response.text)
            (element,) = [
                ele
                for ele in root
                if ele.tag.endswith("Url") and ele.get("type") == "application/json"
            ]
            self._search_options = {
                e.get("name"): {"title": e.get("title"), "options": [o.get("value") for o in e]}
                for e in element
                # remove options controlled by SearchResults
                if e.get("name") not in ["format", "pi", "si", "c", "id", "pw"]
            }
        return self._search_options
