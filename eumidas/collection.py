"""Module containing the Data Store Collection class."""
import re
from functools import total_ordering

import requests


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
        response = requests.get(url, params={"format": "json"})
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
    def identifier(self):
        """Data Store ID of the collection"""
        return self._id

    def search(
        self,
        start=None,
        end=None,
        bbox=None,
        geometry=None,
        satellite=None,
        timeliness=None,
        sort=None,
        geo_uid=None,
        limit=100,
    ):
        """Product search inside the collection

        Arguments:
            start (optional): after start date
            end (optional): before end date
            bbox (optional): intersecting bounding box
            geometry (optional): with geometry
            satellite (optional): of platform or mission
            timeliness (optional): of a given timeliness
            sort (optional): sort results by
            geo_uid (optional): ?
            limit (optional): limit results
        """
        if hasattr(start, "isoformat"):
            start = start.isoformat()
        if hasattr(end, "isoformat"):
            end = end.isoformat()
        query = dict(
            start=start,
            end=end,
            bbox=bbox,
            geometry=geometry,
            satellite=satellite,
            timeliness=timeliness,
            sort=sort,
            geo_uid=geo_uid,
        )
        product_ids = self._search_products(limit, **query)
        products = [self.datastore.get_product(self._id, product_id) for product_id in product_ids]
        return products

    def _search_products(self, limit, **query):
        results_per_page = min(self._search_results_per_page, limit)
        _params = {
            "format": "json",
            "pi": self._id,
            "c": results_per_page,
            "dtstart": query.get("start"),
            "dtend": query.get("end"),
            "bbox": query.get("bbox"),
            "geo": query.get("geometry"),
            "sat": query.get("satellite"),
            "timeliness": query.get("timeliness"),
            "sort": query.get("sort"),
            "id": query.get("geo_uid"),
        }
        # drop None values
        params = {key: value for key, value in _params.items() if value is not None}
        url = self.datastore.urls.get("datastore", "search")
        product_ids = []
        with requests.Session() as session:
            for start_index in range(0, limit, results_per_page):
                params["si"] = start_index
                response = session.get(url, params=params)
                response.raise_for_status()
                content = response.json()
                total_results = content["properties"]["totalResults"]
                page_results = [feature["id"] for feature in content["features"]]
                product_ids.extend(page_results)
                if len(product_ids) >= total_results:
                    break
        expected = min(total_results, limit)
        total = len(product_ids)
        assert expected <= total, f"Expected {expected}, but only recieved {total}"
        return product_ids[:limit]
