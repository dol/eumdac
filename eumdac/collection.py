"""Module containing the Data Store Collection related classes."""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import total_ordering
from typing import TYPE_CHECKING
from xml.etree import ElementTree

import requests

if TYPE_CHECKING:  # pragma: no cover
    import sys
    from typing import Any, Optional

    if sys.version_info < (3, 9):
        from typing import Generator, Mapping, MutableMapping, Pattern
    else:
        from collections.abc import Mapping, MutableMapping, Generator
        from re import Pattern
    from eumdac.datastore import DataStore
    from eumdac.product import Product

from eumdac.errors import EumdacError, eumdac_raise_for_status
from eumdac.request import get
import eumdac.common


class SearchResults:
    """Iterable results for a search of a given Data Store collection.

    Usage:
    >>> results = collection.search(parameters)
    >>> number_found = results.total_results
    >>> for product in results:
    >>>     print(product)

    Attributes
    ----------
    - `collection`: *Collection*

    Parameters
    ----------
    - `total_results`: *int*
        Number of total results in the search.
    - `query`: *dict*
        Query parameters for the search.

    Methods
    -------
    - `update_query(**query)`: *SearchResults*
        Perform a new search updating the current params with `query` and return its results. Does not modify this instance.
    - `first`: *Product*
        Return the first product of the search.
    """

    collection: Collection
    _query: MutableMapping[str, Optional[str]]
    _total_results: int = -1
    _items_per_page: int = 100
    _extract_sensing_time: Pattern[str] = re.compile(
        r"(?P<start>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
        r"\d*Z?[\\/]+"
        r"(?P<end>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
    )
    _extract_ingestion_time: Pattern[str] = re.compile(
        r"(?P<updated>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
    )

    def __init__(self, collection: Collection, query: Mapping[str, Any]) -> None:
        """Init the SearchResults for searching 'collection' based on 'query'.

        Does not perform the search yet.
        """

        self.collection = collection
        self.query = query  # type: ignore[assignment]
        # Use bigger pages for brief searches
        if self.query["set"] == "brief":
            self._items_per_page = 500

    def __contains__(self, product: Product) -> bool:
        """Return true if 'product' is among the search results.

        Iterates over the whole result set in the worst case.
        """

        # if this is used more often, maybe better implement a bisection
        # on page loading to find the product
        for item in self.__iter__():
            if product == item:
                return True
        return False

    def get_first_page_handle_dupes(
        self, params: MutableMapping["str", Any], date: str
    ) -> Generator[Product, None, None]:
        page_json = self._load_page(params)
        self._total_results = int(page_json["totalResults"])
        # check if last product of previous page matches first product of new resutl
        # pop from list if it does.
        query_dtstart_string = date
        query_start_time_format = (
            "%Y-%m-%dT%H:%M:%S.%f" if "." in query_dtstart_string else "%Y-%m-%dT%H:%M:%S"
        )
        query_date_time = datetime.strptime(query_dtstart_string, query_start_time_format)
        items_to_remove = []
        for item in page_json["features"]:
            ingestion_time = self._extract_ingestion_time.search(  # type: ignore[union-attr]
                item["properties"]["updated"]  # type: ignore[index]
            ).groupdict()
            product_updated_string = ingestion_time["updated"]
            product_updated_time_format = (
                "%Y-%m-%dT%H:%M:%S.%f" if "." in product_updated_string else "%Y-%m-%dT%H:%M:%S"
            )
            # doesnt work if updated time has more than 5 digits of microseconds
            product_updated_datetime = datetime.strptime(
                product_updated_string, product_updated_time_format
            )
            sensing_time = self._extract_sensing_time.search(  # type: ignore[union-attr]
                item["properties"]["date"]  # type: ignore[index]
            ).groupdict()
            product_dtstart_string = sensing_time["start"]
            product_dt_time_format = (
                "%Y-%m-%dT%H:%M:%S.%f" if "." in product_dtstart_string else "%Y-%m-%dT%H:%M:%S"
            )
            product_dtstart_datetime = datetime.strptime(
                product_dtstart_string, product_dt_time_format
            )
            if "sort" in params and params["sort"] == "start,time,1":
                if product_dtstart_datetime <= query_date_time:
                    items_to_remove.append(item)
            elif "sort" in params and params["sort"] == "publicationDate,,1":
                if product_updated_datetime <= query_date_time:
                    items_to_remove.append(item)
            elif "sort" in params and params["sort"] == "publicationDate,,0":
                if product_updated_datetime >= query_date_time:
                    items_to_remove.append(item)
            else:
                if product_dtstart_datetime >= query_date_time:
                    items_to_remove.append(item)

        for item in items_to_remove:
            page_json["features"].remove(item)

        yield from self._yield_products(page_json)

    def get_for_range(
        self, range_results: range, params: MutableMapping["str", Any]
    ) -> Generator[Product, None, None]:
        for start_index in range_results:
            params["si"] = start_index
            page_json = self._load_page(params)
            yield from self._yield_products(page_json)
            # check if the start index is 10000 - the items per page, and is less than the expected
            # results
            if start_index == 10000 - self._items_per_page and self._total_results > 10000:
                last_product = page_json["features"][-1]
                params["si"] = 0
                # check if sort is ascending by sensing start time
                if "sort" in params and params["sort"] == "start,time,1":
                    # get date from last product on page
                    sensing_time = self._extract_sensing_time.search(  # type: ignore[union-attr]
                        last_product["properties"]["date"]  # type: ignore[index]
                    ).groupdict()
                    date = sensing_time["start"]
                    # set dt start to the start date of the last product on the page
                    params["dtstart"] = date
                    # load first page and yield results
                    yield from self.get_first_page_handle_dupes(params, date)
                    # create range to get more than the first page of the new query
                    range_results = range(
                        self._items_per_page, min(self._total_results, 10000), self._items_per_page
                    )
                    # recursively call self to continue to get products
                    yield from self.get_for_range(range_results, params)
                # check if sort is by publication date descending
                elif "sort" in params and params["sort"] == "publicationDate,,0":
                    # get updated time of last product on page
                    ingestion_time = self._extract_ingestion_time.search(  # type: ignore[union-attr]
                        last_product["properties"]["updated"]  # type: ignore[index]
                    ).groupdict()
                    date = ingestion_time["updated"]
                    # check if the publication is set in the params with a beggining and end
                    if "publication" in params and "," in params["publication"]:
                        publication_string = params["publication"]
                        # Change end publication date to be last products updated date
                        publication_string = publication_string.split(",")[0] + f",{date}]"
                        params["publication"] = publication_string
                    # check if publication is present but only the first date
                    elif "publication" in params and params["publication"][0] == "[":
                        # append last products updated time to be the new end date
                        publication_string = params["publication"] + f",{date}]"
                        params["publication"] = publication_string
                    # otherwise change publication param to be the updated time of last product
                    else:
                        publication_string = f"{date}]"
                        params["publication"] = publication_string
                    # same call as above
                    page_json = self._load_page(params)
                    self._total_results = int(page_json["totalResults"])
                    # check if last product of previous page matches first product of new resutl
                    # pop from list if it does.
                    if page_json["features"][0]["id"] == last_product["id"]:
                        page_json["features"].pop(0)
                    yield from self._yield_products(page_json)
                    range_results = range(
                        self._items_per_page, min(self._total_results, 10000), self._items_per_page
                    )
                    yield from self.get_for_range(range_results, params)
                # check if the sort is by publication date descending
                elif "sort" in params and params["sort"] == "publicationDate,,1":
                    # get update date of last product on page
                    ingestion_time = self._extract_ingestion_time.search(  # type: ignore[union-attr]
                        last_product["properties"]["updated"]  # type: ignore[index]
                    ).groupdict()
                    date = ingestion_time["updated"]
                    # check if publication is set with beginning and end
                    if "publication" in params and "," in params["publication"]:
                        publication_string = params["publication"]
                        # get end part of the publication param
                        publication_string = publication_string.split(",")[1]
                        # prepend update date of last product on page to publication string
                        publication_string = f"[{date}," + publication_string
                        params["publication"] = publication_string
                    # check if only the end of the publication date is present
                    elif "publication" in params and params["publication"][-1] == "]":
                        # prepend date of last product to existing publication date
                        publication_string = f"[{date}" + "," + params["publication"]
                        params["publication"] = publication_string
                    # otherwise set publication param to be update time of last product on page
                    else:
                        publication_string = f"[{date}"
                        params["publication"] = publication_string
                    # same as above
                    yield from self.get_first_page_handle_dupes(params, date)
                    range_results = range(
                        self._items_per_page, min(self._total_results, 10000), self._items_per_page
                    )
                    yield from self.get_for_range(range_results, params)
                # otherwise we assume that the sort is descending by sensing start time
                else:
                    # get start date of last product on page
                    sensing_time = self._extract_sensing_time.search(  # type: ignore[union-attr]
                        last_product["properties"]["date"]  # type: ignore[index]
                    ).groupdict()
                    date = sensing_time["start"]
                    # set dtend to be the start date of the last product on the page
                    params["dtend"] = sensing_time["end"]
                    # same as above
                    yield from self.get_first_page_handle_dupes(params, date)
                    range_results = range(
                        self._items_per_page, min(self._total_results, 10000), self._items_per_page
                    )
                    yield from self.get_for_range(range_results, params)

    def __iter__(self) -> Generator[Product, None, None]:
        """Iterate the found products, querying the next page if needed."""
        params = self._get_request_params()
        # work around for bug, found that certain products are missed when dtend is not set
        # to ensure consistent data forcing dtend to be set if users do not set an end
        if "dtend" not in params:
            params["dtend"] = datetime.now().replace(microsecond=0).isoformat()
        page_json = self._load_page(params)
        self._total_results = int(page_json["totalResults"])
        yield from self._yield_products(page_json)
        range_results = range(
            self._items_per_page, min(self._total_results, 10000), self._items_per_page
        )
        yield from self.get_for_range(range_results, params)

    def __len__(self) -> int:
        """Return total results."""
        return self.total_results

    def __repr__(self) -> str:
        """Represent the search as `collection` and `query` performed."""
        return f"{self.__class__}({self.collection}, {self.query})"

    @property
    def total_results(self) -> int:
        """Number of total results in the search."""
        if self._total_results == -1:
            params = self._get_request_params()
            params["c"] = 0
            page_json = self._load_page(params)
            self._total_results = int(page_json["totalResults"])
        return self._total_results

    @property
    def query(self) -> MutableMapping[str, Optional[str]]:
        """Query performed to get the search results."""
        return {**self._query}

    @query.setter
    def query(self, query: Mapping[str, Any]) -> None:
        """Set the query terms."""
        valid_keys = set(self.collection.search_options)
        new_keys = set(query)
        diff = new_keys.difference(valid_keys)
        if diff:
            raise CollectionError(f"invalid search options {diff}, valid options are {valid_keys}")
        self._query = {
            key: None if query.get(key) is None else str(query.get(key)) for key in valid_keys
        }
        if hasattr(query.get("dtstart"), "isoformat"):
            self._query["dtstart"] = query["dtstart"].isoformat()
        if hasattr(query.get("dtend"), "isoformat"):
            self._query["dtend"] = query["dtend"].isoformat()

    def first(self) -> Optional[Product]:
        """Return the first product of the search."""
        params = self._get_request_params()
        params["c"] = 1
        page_json = self._load_page(params)
        self._total_results = page_json["totalResults"]
        if self._total_results == 0:
            return None
        return next(self._yield_products(page_json))

    def update_query(self, **query: Any) -> SearchResults:
        """Perform a new search updating the current params with `query` and return its results. Does not modify this instance."""
        new_query = {**self._query, **query}
        return SearchResults(self.collection, new_query)

    def _load_page(
        self, params: Mapping[str, Any], session: Optional[requests.Session] = None
    ) -> MutableMapping[str, Any]:
        """Fetch the next page of the search."""
        auth = self.collection.datastore.token.auth
        url = self.collection.datastore.urls.get("datastore", "search")
        session = None
        if session is None:
            response = get(
                url,
                params=params,
                auth=auth,
                headers=eumdac.common.headers,
            )
        else:
            response = session.get(url, params=params, auth=auth, headers=eumdac.common.headers)
        eumdac_raise_for_status(
            f"Search query load page failed for {self.collection} with {self._query}",
            response,
            CollectionError,
        )
        return response.json()

    def _yield_products(self, page_json: Mapping[str, Any]) -> Generator[Product, None, None]:
        """Return all products."""
        collection_id = str(self.collection)
        for feature in page_json["features"]:
            product = self.collection.datastore.get_product_from_search_feature(
                collection_id, feature
            )
            yield product

    def _get_request_params(self) -> MutableMapping[str, Any]:
        """Build the search request parameters from 'query'."""
        return {
            "format": "json",
            "pi": str(self.collection),
            "si": 0,
            "c": self._items_per_page,
            **{key: value for key, value in self._query.items() if value is not None},
        }


@total_ordering
class Collection:
    """Collection from Data Store.

    Provides access to the collection metadata and allows performing searches of its products.

    Attributes
    ----------
    - `datastore`: *DataStore*

    Properties
    ----------
    - `abstract`: *str*
        Detailed description of the collection products.
    - `title`: *str*
    - `medatadata`: *dict*
    - `product_type`: *str*
    - `search_options`: *dict*
        Dictionary of available search options for the collection.

    Methods
    -------
    - `search(**query)`: *SearchResults*
        Perform a product search inside the collection
    """

    _id: str
    _title: Optional[str]
    datastore: DataStore
    _geometry: Optional[Mapping[str, Any]] = None
    _properties: Optional[Mapping[str, Any]] = None
    _search_options: Optional[Mapping[str, Any]] = None
    # Title and abstract come with squences of whitespace in the text.
    # We use this regex to substitue them with a normal space.
    _whitespaces: Pattern[str] = re.compile(r"\s+")

    def __init__(
        self, collection_id: str, datastore: DataStore, title: Optional[str] = None
    ) -> None:
        """Init the collection.

        Arguments
        ---------
        - `collection_id`: *str*
            Id of the collection in Data Store.
        - `datastore`: *DataStore*
            Reference to Data Store.
        - `title`: *str, optional, internal*
            Collection title, used by DataStore when listing collections
        """

        self._id = collection_id
        self.datastore = datastore
        self._title = self._whitespaces.sub(" ", title) if title else None

    def __str__(self) -> str:
        return self._id

    def __repr__(self) -> str:
        return f"{self.__class__}({self._id})"

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, self.__class__) and self._id == other._id

    def __lt__(self, other: Collection) -> bool:
        return self._id < other._id

    def _ensure_properties(self) -> None:
        """Fetch properties from Data Store, unless they were already requested."""
        if self._properties is not None:
            return
        url = self.datastore.urls.get(
            "datastore", "browse collection", vars={"collection_id": self._id}
        )
        auth = self.datastore.token.auth
        response = get(
            url,
            params={"format": "json"},
            auth=auth,
            headers=eumdac.common.headers,
        )
        eumdac_raise_for_status(
            f"Could not get properties of {self._id}", response, CollectionError
        )
        geometry = response.json()["collection"]["geometry"]
        properties = response.json()["collection"]["properties"]
        properties.pop("links")
        self._geometry = geometry
        self._properties = properties
        title = properties["title"]
        abstract = properties["abstract"]
        self._properties["title"] = self._whitespaces.sub(" ", title)  # type: ignore[index]
        self._properties["abstract"] = self._whitespaces.sub(" ", abstract)  # type: ignore[index]

    @property
    def abstract(self) -> str:
        """Detailed description of the collection products."""
        self._ensure_properties()
        return str(self._properties["abstract"])  # type: ignore[index]

    @property
    def title(self) -> str:
        """Collection title."""
        if self._title:
            return self._title
        else:
            self._ensure_properties()
            return str(self._properties["title"])  # type: ignore[index]

    @property
    def metadata(self) -> Mapping[str, Any]:
        """Collection metadata."""
        self._ensure_properties()
        return {
            "geometry": self._geometry.copy(),  # type: ignore[union-attr]
            "properties": self._properties.copy(),  # type: ignore[union-attr]
        }

    @property
    def product_type(self) -> Optional[str]:
        """Product type."""
        self._ensure_properties()
        auth = self.datastore.token.auth
        url = self.datastore.urls.get("tailor", "products")
        response = get(
            url,
            auth=auth,
            headers=eumdac.common.headers,
        )
        eumdac_raise_for_status(f"Could not get search product type", response, CollectionError)
        api_response = json.loads(response.text)

        collection_ids = [i["pn_id"] for i in api_response["data"]]
        product_types = [i["id"] for i in api_response["data"]]
        product_types_dict = dict(zip(product_types, collection_ids))

        for key, value in product_types_dict.items():
            if type(value) == list:
                if self._id in value:
                    return key
            else:
                if self._id == value:
                    return key
        return None

    def search(self, **query: Any) -> SearchResults:
        """Product search inside the collection.

        Note: search parameters differ depending on the collection
        they can be listed with the property search_options
        """
        return SearchResults(self, query)

    @property
    def search_options(self) -> Mapping[str, Any]:
        """Dictionary of available search options for the collection."""
        if self._search_options is None:
            # load remote options
            # this lines may change when the new version of DT offers
            # a way to load collection specific options
            url_static = self.datastore.urls.get("datastore", "search options")
            url = url_static + "?pi=" + self._id
            auth = self.datastore.token.auth
            response = get(
                url,
                auth=auth,
                headers=eumdac.common.headers,
            )
            eumdac_raise_for_status(
                f"Could not get search options for {self._id}", response, CollectionError
            )
            root = ElementTree.fromstring(response.text)
            (element,) = [
                ele
                for ele in root
                if ele.tag.endswith("Url") and ele.get("type") == "application/json"
            ]
            self._search_options = {
                str(e.get("name")): {
                    "title": e.get("title"),
                    "options": [o.get("value") for o in e],
                }
                for e in element
                # remove options controlled by SearchResults
                if e.get("name") not in ["format", "pi", "si", "c", "id", "pw"]
                and e.get("name") is not None
            }
        return self._search_options


class CollectionError(EumdacError):
    """Errors related to collections"""
