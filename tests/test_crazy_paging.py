from datetime import datetime

from eumdac.token import AccessToken
from eumdac.datastore import DataStore
from eumdac.collection import Collection, CollectionError, SearchResults
import unittest
from unittest import mock
from unittest.mock import MagicMock
from unittest.mock import patch
from tests.base import FakeCollection, FakeProduct
import copy


get_request_return_desc = {
    "format": "json",
    "pi": "collection",
    "si": 0,
    "c": 500,
    "set": "brief",
    "sort": "start,time,1",
}

get_request_return_asc = {
    "format": "json",
    "pi": "collection",
    "si": 0,
    "c": 500,
    "set": "brief",
    "sort": "start,time,0",
}

get_request_return_def = {"format": "json", "pi": "collection", "si": 0, "c": 500, "set": "brief"}

get_request_return_pub_desc = {
    "format": "json",
    "pi": "collection",
    "si": 0,
    "c": 500,
    "set": "brief",
    "sort": "publicationDate,,1",
}

get_request_return_pub_asc = {
    "format": "json",
    "pi": "collection",
    "si": 0,
    "c": 500,
    "set": "brief",
    "sort": "publicationDate,,0",
}


load_page_result_one = {
    "id": "fakeid",
    "type": "FeatureCollection",
    "totalResults": 19000,
    "itemsPerPage": 500,
    "startIndex": 0,
    "features": [
        {
            "type": "Feature",
            "id": "FAKE_PRODUCT_ID",
            "properties": {
                "type": "Properties",
                "date": "2014-09-29T13:39:00Z/2014-09-29T15:17:59Z",
                "updated": "2022-03-21T19:41:33.714Z",
            },
        }
    ],
}
load_page_result_two = {
    "id": "fakeid",
    "type": "FeatureCollection",
    "totalResults": 9000,
    "itemsPerPage": 500,
    "startIndex": 0,
    "features": [
        {
            "type": "Feature",
            "id": "FAKE_PRODUCT_ID",
            "properties": {
                "type": "Properties",
                "date": "2014-09-28T13:39:00Z/2014-09-29T15:17:59Z",
                "updated": "2022-03-20T19:41:33.714Z",
            },
        }
    ],
}


# the following side effects are used to determine which fake page result we want to return,
# since we dont actually care about real results these are used to simulate the response when load_page is called
def load_page_side_effect(params):
    if "dtstart" not in params:
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    elif "dtstart" in params and params["dtstart"] == "2014-09-29T13:39:00":
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_asc(params):
    if params["dtend"] == "2014-09-29T15:17:59":
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["totalResults"] = 9000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    else:
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["totalResults"] = 19000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_pub_desc(params):
    if "publication" not in params:
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    elif "publication" in params and params["publication"] == "[2022-03-21T19:41:33.714":
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_pub_asc(params):
    if "publication" in params and params["publication"] == "2022-03-20T19:41:33.714]":
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["totalResults"] = 9000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    else:
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["totalResults"] = 19000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


# this side effect is used to return a FakeProduct from the page_json
# Since we dont care about the content here we just use the FakeProduct() created in base.py
def yield_products_side_effect(page_json):
    products = []
    for feature in page_json["features"]:
        products.append(FakeProduct(feature["id"]))
    return products


class TestCrazyPaging(unittest.TestCase):

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of sensing start descending
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    @patch(
        "eumdac.collection.SearchResults._yield_products",
        new=mock.Mock(side_effect=yield_products_side_effect),
    )
    @patch(
        "eumdac.collection.SearchResults._get_request_params",
        new=mock.Mock(return_value=get_request_return_desc),
    )
    @patch(
        "eumdac.collection.SearchResults._load_page",
        new=mock.Mock(side_effect=load_page_side_effect),
    )
    def test_crazy_page_sense_desc(self):
        query = {"pi": "collection", "sort": "start,time,1", "set": "brief"}

        search_options = {
            "pi": {},
            "set": {},
            "sort": {},
            "dtstart": {},
            "dtend": {},
        }
        col = FakeCollection(search_options=search_options)

        search_results_instance = SearchResults(col, query)

        count = 0
        for product in search_results_instance:
            count += 1
        # we are returning one fake product per page, so with an arbitray total results size of 19000 we expect to have 38 products
        # within the result, however we handle duplicates that comes from overlapping ranges when we move to the next search after 10k
        # to accomodate this and enure that we are testing this method and removing a product we adjust the product in the search after 10k
        # to meet the requirements of the duplicate check. This means we expect 37 products for our 19000 total result search
        self.assertEqual(37, count)
        self.assertEqual(search_results_instance._load_page.call_count, 38)

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of sensing start asc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    @patch(
        "eumdac.collection.SearchResults._yield_products",
        new=mock.Mock(side_effect=yield_products_side_effect),
    )
    @patch(
        "eumdac.collection.SearchResults._get_request_params",
        new=mock.Mock(return_value=get_request_return_asc),
    )
    @patch(
        "eumdac.collection.SearchResults._load_page",
        new=mock.Mock(side_effect=load_page_side_effect_asc),
    )
    def test_crazy_page_sense_asc(self):
        query = {"pi": "collection", "sort": "start,time,0", "set": "brief"}

        search_options = {
            "pi": {},
            "set": {},
            "sort": {},
            "dtstart": {},
            "dtend": {},
        }
        col = FakeCollection(search_options=search_options)

        search_results_instance = SearchResults(col, query)

        count = 0
        for product in search_results_instance:
            count += 1

        # we are returning one fake product per page, so with an arbitray total results size of 19000 we expect to have 38 products
        # within the result, however we handle duplicates that comes from overlapping ranges when we move to the next search after 10k
        # to accomodate this and enure that we are testing this method and removing a product we adjust the product in the search after 10k
        # to meet the requirements of the duplicate check. This means we expect 37 products for our 19000 total result search
        self.assertEqual(37, count)
        self.assertEqual(search_results_instance._load_page.call_count, 38)

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of publication date desc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    @patch(
        "eumdac.collection.SearchResults._yield_products",
        new=mock.Mock(side_effect=yield_products_side_effect),
    )
    @patch(
        "eumdac.collection.SearchResults._get_request_params",
        new=mock.Mock(return_value=get_request_return_pub_desc),
    )
    @patch(
        "eumdac.collection.SearchResults._load_page",
        new=mock.Mock(side_effect=load_page_side_effect_pub_desc),
    )
    def test_crazy_page_pub_desc(self):
        query = {"pi": "collection", "sort": "publicationDate,,1", "set": "brief"}

        search_options = {
            "pi": {},
            "set": {},
            "sort": {},
            "dtstart": {},
            "dtend": {},
        }
        col = FakeCollection(search_options=search_options)

        search_results_instance = SearchResults(col, query)

        count = 0
        for product in search_results_instance:
            count += 1

        # we are returning one fake product per page, so with an arbitray total results size of 19000 we expect to have 38 products
        # within the result, however we handle duplicates that comes from overlapping ranges when we move to the next search after 10k
        # to accomodate this and enure that we are testing this method and removing a product we adjust the product in the search after 10k
        # to meet the requirements of the duplicate check. This means we expect 37 products for our 19000 total result search
        self.assertEqual(37, count)
        self.assertEqual(search_results_instance._load_page.call_count, 38)

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of publication date asc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    @patch(
        "eumdac.collection.SearchResults._yield_products",
        new=mock.Mock(side_effect=yield_products_side_effect),
    )
    @patch(
        "eumdac.collection.SearchResults._get_request_params",
        new=mock.Mock(return_value=get_request_return_pub_asc),
    )
    @patch(
        "eumdac.collection.SearchResults._load_page",
        new=mock.Mock(side_effect=load_page_side_effect_pub_asc),
    )
    def test_crazy_page_pub_asc(self):
        query = {"pi": "collection", "sort": "publicationDate,,0", "set": "brief"}

        search_options = {
            "pi": {},
            "set": {},
            "sort": {},
            "dtstart": {},
            "dtend": {},
        }
        col = FakeCollection(search_options=search_options)

        search_results_instance = SearchResults(col, query)

        count = 0
        for product in search_results_instance:
            count += 1

        # we are returning one fake product per page, so with an arbitray total results size of 19000 we expect to have 38 products
        # within the result, however we handle duplicates that comes from overlapping ranges when we move to the next search after 10k
        # to accomodate this and enure that we are testing this method and removing a product we adjust the product in the search after 10k
        # to meet the requirements of the duplicate check. This means we expect 37 products for our 19000 total result search
        self.assertEqual(37, count)
        self.assertEqual(search_results_instance._load_page.call_count, 38)

    # this test is to test the crazy paging implementation on collection.Searchresults. without passing a sort value which defaults to sensing
    # start ascending
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    @patch(
        "eumdac.collection.SearchResults._yield_products",
        new=mock.Mock(side_effect=yield_products_side_effect),
    )
    @patch(
        "eumdac.collection.SearchResults._get_request_params",
        new=mock.Mock(return_value=get_request_return_def),
    )
    @patch(
        "eumdac.collection.SearchResults._load_page",
        new=mock.Mock(side_effect=load_page_side_effect_asc),
    )
    def test_crazy_page_sense_default(self):
        query = {"pi": "collection", "set": "brief"}

        search_options = {
            "pi": {},
            "set": {},
            "sort": {},
            "dtstart": {},
            "dtend": {},
        }
        col = FakeCollection(search_options=search_options)

        search_results_instance = SearchResults(col, query)

        count = 0
        for product in search_results_instance:
            count += 1

        # we are returning one fake product per page, so with an arbitray total results size of 19000 we expect to have 38 products
        # within the result, however we handle duplicates that comes from overlapping ranges when we move to the next search after 10k
        # to accomodate this and enure that we are testing this method and removing a product we adjust the product in the search after 10k
        # to meet the requirements of the duplicate check. This means we expect 37 products for our 19000 total result search
        self.assertEqual(37, count)
        self.assertEqual(search_results_instance._load_page.call_count, 38)
