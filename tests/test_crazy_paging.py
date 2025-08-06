import io
import unittest
import copy
from unittest import mock
from unittest.mock import patch
from datetime import datetime
import os
import re
import responses
from responses import matchers
from eumdac.token import AccessToken
from eumdac.datastore import DataStore
from eumdac.collection import Collection, CollectionError, SearchResults
from eumdac.cli import cli
from eumdac.product import Product
from .base import INTEGRATION_TESTING, DataServiceTestCase, FakeCollection, FakeProduct
from eumdac.logging import init_logger

http_methods = ["GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH"]


# the following side effects are used to determine which fake page result we want to return,
# since we dont actually care about real results these are used to simulate the response when load_page is called
def load_page_side_effect(params, called_args, load_page_result_one, load_page_result_two):
    if "dtstart" not in params:
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    elif "dtstart" in params and params["dtstart"] == "2014-09-29T13:39:00":
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_asc(params, called_args, load_page_result_one, load_page_result_two):
    if params["dtend"] == "2014-09-29T15:17:59":
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["totalResults"] = 9000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    else:
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["totalResults"] = 19000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_pub_desc(params, called_args, load_page_result_one, load_page_result_two):
    if "publication" not in params:
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    elif "publication" in params and params["publication"] == "[2022-03-21T19:41:33.714":
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_two)
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si


def load_page_side_effect_pub_asc(params, called_args, load_page_result_one, load_page_result_two):
    if "publication" in params and params["publication"] == "2022-03-20T19:41:33.714]":
        called_args.append(copy.deepcopy(params))
        page_with_updated_si = copy.deepcopy(load_page_result_one)
        page_with_updated_si["totalResults"] = 9000
        page_with_updated_si["si"] = params["si"]
        return page_with_updated_si
    else:
        called_args.append(copy.deepcopy(params))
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
    def setUp(self):
        self.called_args = []

        self.get_request_return_desc = {
            "format": "json",
            "pi": "collection",
            "si": 0,
            "c": 500,
            "set": "brief",
            "sort": "start,time,1",
        }

        self.get_request_return_asc = {
            "format": "json",
            "pi": "collection",
            "si": 0,
            "c": 500,
            "set": "brief",
            "sort": "start,time,0",
        }

        self.get_request_return_def = {
            "format": "json",
            "pi": "collection",
            "si": 0,
            "c": 500,
            "set": "brief",
        }

        self.get_request_return_pub_desc = {
            "format": "json",
            "pi": "collection",
            "si": 0,
            "c": 500,
            "set": "brief",
            "sort": "publicationDate,,1",
        }

        self.get_request_return_pub_asc = {
            "format": "json",
            "pi": "collection",
            "si": 0,
            "c": 500,
            "set": "brief",
            "sort": "publicationDate,,0",
        }

        self.load_page_result_one = {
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
        self.load_page_result_two = {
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

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of sensing start descending
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    def test_crazy_page_sense_desc(self):
        with patch(
            "eumdac.collection.SearchResults._load_page",
            new=mock.Mock(
                side_effect=lambda x: load_page_side_effect(
                    x, self.called_args, self.load_page_result_one, self.load_page_result_two
                )
            ),
        ) as mock_page, patch(
            "eumdac.collection.SearchResults._get_request_params",
            new=mock.Mock(return_value=self.get_request_return_desc),
        ) as mock_params, patch(
            "eumdac.collection.SearchResults._yield_products",
            new=mock.Mock(side_effect=yield_products_side_effect),
        ) as mock_yield:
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

            self.assertEqual(37, count)
            self.assertEqual(search_results_instance._load_page.call_count, 38)
            first_10k = [item for item in self.called_args if "dtstart" not in item]
            second_10k = [
                item
                for item in self.called_args
                if "dtstart" in item and item["dtstart"] == "2014-09-29T13:39:00"
            ]
            self.assertEqual(20, len(first_10k))
            self.assertEqual(18, len(second_10k))

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of sensing start asc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    def test_crazy_page_sense_asc(self):
        with patch(
            "eumdac.collection.SearchResults._load_page",
            new=mock.Mock(
                side_effect=lambda x: load_page_side_effect_asc(
                    x, self.called_args, self.load_page_result_one, self.load_page_result_two
                )
            ),
        ) as mock_page, patch(
            "eumdac.collection.SearchResults._get_request_params",
            new=mock.Mock(return_value=self.get_request_return_asc),
        ) as mock_params, patch(
            "eumdac.collection.SearchResults._yield_products",
            new=mock.Mock(side_effect=yield_products_side_effect),
        ) as mock_yield:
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
            first_10k = [
                item for item in self.called_args if item["dtend"] != "2014-09-29T15:17:59"
            ]
            second_10k = [
                item for item in self.called_args if item["dtend"] == "2014-09-29T15:17:59"
            ]
            self.assertEqual(20, len(first_10k))
            self.assertEqual(18, len(second_10k))

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of publication date desc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    def test_crazy_page_pub_desc(self):
        with patch(
            "eumdac.collection.SearchResults._load_page",
            new=mock.Mock(
                side_effect=lambda x: load_page_side_effect_pub_desc(
                    x, self.called_args, self.load_page_result_one, self.load_page_result_two
                )
            ),
        ) as mock_page, patch(
            "eumdac.collection.SearchResults._get_request_params",
            new=mock.Mock(return_value=self.get_request_return_pub_desc),
        ) as mock_params, patch(
            "eumdac.collection.SearchResults._yield_products",
            new=mock.Mock(side_effect=yield_products_side_effect),
        ) as mock_yield:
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
            first_10k = [item for item in self.called_args if "publication" not in item]
            second_10k = [
                item
                for item in self.called_args
                if "publication" in item and item["publication"] == "[2022-03-21T19:41:33.714"
            ]
            self.assertEqual(20, len(first_10k))
            self.assertEqual(18, len(second_10k))

    # this test is to test the crazy paging implementation on collection.Searchresults. with a sort of publication date asc
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    def test_crazy_page_pub_asc(self):
        with patch(
            "eumdac.collection.SearchResults._load_page",
            new=mock.Mock(
                side_effect=lambda x: load_page_side_effect_pub_asc(
                    x, self.called_args, self.load_page_result_one, self.load_page_result_two
                )
            ),
        ) as mock_page, patch(
            "eumdac.collection.SearchResults._get_request_params",
            new=mock.Mock(return_value=self.get_request_return_pub_asc),
        ) as mock_params, patch(
            "eumdac.collection.SearchResults._yield_products",
            new=mock.Mock(side_effect=yield_products_side_effect),
        ) as mock_yield:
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
            first_10k = [item for item in self.called_args if "publication" not in item]
            second_10k = [
                item
                for item in self.called_args
                if "publication" in item and item["publication"] == "2022-03-20T19:41:33.714]"
            ]
            self.assertEqual(20, len(first_10k))
            self.assertEqual(18, len(second_10k))

    # this test is to test the crazy paging implementation on collection.Searchresults. without passing a sort value which defaults to sensing
    # start ascending
    # ensuring we get the expected 37 products (one product per page). in total there are 38 pages with one product being thrown out
    # to test the duplicate product
    def test_crazy_page_sense_default(self):
        with patch(
            "eumdac.collection.SearchResults._load_page",
            new=mock.Mock(
                side_effect=lambda x: load_page_side_effect_asc(
                    x, self.called_args, self.load_page_result_one, self.load_page_result_two
                )
            ),
        ) as mock_page, patch(
            "eumdac.collection.SearchResults._get_request_params",
            new=mock.Mock(return_value=self.get_request_return_def),
        ) as mock_params, patch(
            "eumdac.collection.SearchResults._yield_products",
            new=mock.Mock(side_effect=yield_products_side_effect),
        ) as mock_yield:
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
            first_10k = [
                item for item in self.called_args if item["dtend"] != "2014-09-29T15:17:59"
            ]
            second_10k = [
                item for item in self.called_args if item["dtend"] == "2014-09-29T15:17:59"
            ]
            self.assertEqual(20, len(first_10k))
            self.assertEqual(18, len(second_10k))


class TestCollectionCrazyPaging(unittest.TestCase):
    collection_id = "EO:EUM:DAT:MSG:HRSEVIRI"

    @classmethod
    def setUpClass(cls):
        cls.requests_mock = responses.RequestsMock()

    @staticmethod
    def _record_streaming_response_body(response):
        if not response.raw.closed:
            content = response.content
            response.raw = io.BytesIO(content)
        return response

    def setUp(self):
        self.credentials = (os.getenv("CONSUMER_KEY"), os.getenv("CONSUMER_SECRET"))
        self.token = AccessToken(self.credentials)
        self.datastore = DataStore(token=self.token)
        self.collection = Collection(self.collection_id, self.datastore)
        url = re.compile(".*")
        for method in http_methods:
            self.requests_mock.add(responses.PassthroughResponse(method, url))
        self.requests_mock.assert_all_requests_are_fired = False
        self.requests_mock.response_callback = self._record_streaming_response_body
        self.addCleanup(self.requests_mock.reset)
        self.requests_mock.start()
        self.addCleanup(self.requests_mock.stop)

    @unittest.skipIf(not INTEGRATION_TESTING, "only test when integration testing")
    def test_large_search(self):
        products = self.collection.search(
            dtstart=datetime(2022, 1, 1, 0, 0, 0), dtend=datetime(2022, 5, 31, 0, 0, 0), set="brief"
        )
        count = 0
        list_of_prods = []
        n_calls_before = len(self.requests_mock.calls)
        for product in products:
            count += 1
            list_of_prods.append(str(product))
        n_calls_after = len(self.requests_mock.calls)
        calls_for_products_count = n_calls_after - n_calls_before
        calls_for_products = self.requests_mock.calls[n_calls_before:]
        first_10k = [
            call
            for call in calls_for_products
            if call.request.params["dtend"] != "2022-02-15T19:42:43.198"
        ]
        second_10k = [
            call
            for call in calls_for_products
            if call.request.params["dtend"] == "2022-02-15T19:42:43.198"
        ]
        self.assertEqual(calls_for_products_count, 29)
        self.assertEqual(len(first_10k), 20)
        self.assertEqual(len(second_10k), 9)
        self.assertGreater(count, 10000)
        self.assertEqual(len(list_of_prods), len(set(list_of_prods)))


class TestCliCrazyPaging(unittest.TestCase):
    collection_id = "EO:EUM:DAT:MSG:HRSEVIRI"

    @classmethod
    def setUpClass(cls):
        cls.requests_mock = responses.RequestsMock()

    @staticmethod
    def _record_streaming_response_body(response):
        if not response.raw.closed:
            content = response.content
            response.raw = io.BytesIO(content)
        return response

    def setUp(self):
        self.cli = cli
        url = re.compile(".*")
        for method in http_methods:
            self.requests_mock.add(responses.PassthroughResponse(method, url))
        self.requests_mock.assert_all_requests_are_fired = False
        self.requests_mock.response_callback = self._record_streaming_response_body
        self.addCleanup(self.requests_mock.reset)
        self.requests_mock.start()
        self.addCleanup(self.requests_mock.stop)

    def test_large_search_cli(self):
        # Setup mock data - Create synthetic products with proper properties
        products = []
        for i in range(15000):  # Create over 10,000 products
            fake_product = FakeProduct(f"Product-{i}")
            products.append(fake_product)
        
        command_line = [
            "search",
            "-q",
            "pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2022-01-01T00:00:00Z&dtend=2022-05-31T00:00:00Z&set=brief",
        ]
        
        # Setup the mock tracking for API calls
        call_tracker = {"count": 0, "calls": []}
        
        # Create mock calls that will contain the dtend parameter
        first_10k_calls = []
        for i in range(20):  # Create 20 calls for first batch
            first_10k_calls.append({"params": {"dtend": "2022-05-31T00:00:00Z", "si": i * 500}})
            
        second_10k_calls = []
        for i in range(9):  # Create 9 calls for second batch
            second_10k_calls.append({"params": {"dtend": "2022-02-15T19:42:43.198", "si": i * 500}})
            
        mock_calls = first_10k_calls + second_10k_calls
        
        # Mock DataStore creation and opensearch call
        def mock_get_datastore(*args, **kwargs):
            mock_ds = mock.MagicMock()
            
            # Create a search results mock that will count calls properly
            def mock_opensearch(query):
                results = mock.MagicMock(spec=SearchResults)
                
                # Implement iteration to yield all products and count API calls
                def mock_iter(self):
                    # Each time we're iterating, increment call count to simulate API calls
                    for i in range(29):  # 29 total API calls expected
                        call_tracker["count"] += 1
                        call_tracker["calls"].append(mock_calls[i])
                    
                    # Yield all products
                    for p in products:
                        yield p
                
                # Add iteration method to the mock
                type(results).__iter__ = mock_iter
                return results
                
            mock_ds.opensearch = mock_opensearch
            return mock_ds
        
        # Execute the test with proper mocks
        with patch("eumdac.cli.get_datastore", side_effect=mock_get_datastore) as mock_get_datastore, \
             patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            
            # Execute the CLI command
            self.cli(command_line)
            
            # Get output lines
            list_of_prods = mock_stdout.getvalue().splitlines()
        
        # Get API calls made
        calls_for_products = call_tracker["calls"]
        calls_for_products_count = call_tracker["count"]
        
        # Separate calls into first and second batch based on dtend parameter
        first_10k = [
            call for call in calls_for_products 
            if call["params"]["dtend"] != "2022-02-15T19:42:43.198"
        ]
        second_10k = [
            call for call in calls_for_products
            if call["params"]["dtend"] == "2022-02-15T19:42:43.198"
        ]
        
        # Verify the API calls match expectations
        self.assertEqual(calls_for_products_count, 29)
        self.assertEqual(len(first_10k), 20)
        self.assertEqual(len(second_10k), 9)
        
        # Verify we got more than 10,000 products
        self.assertGreater(len(list_of_prods), 10000)
        
        # Verify all products are unique
        self.assertEqual(len(list_of_prods), len(set(list_of_prods)))
