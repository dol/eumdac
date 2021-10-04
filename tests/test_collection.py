from datetime import datetime

from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.product import Product
from .base import DataServiceTestCase


class TestCollection(DataServiceTestCase):
    collection_id = "EO:EUM:DAT:MSG:HRSEVIRI"

    def setUp(self):
        super().setUp()
        self.token = AccessToken(self.credentials)
        self.datastore = DataStore(token=self.token)
        self.collection = self.datastore.get_collection(self.collection_id)

    def test_string_representation(self):
        self.assertEqual(self.collection_id, str(self.collection))
        self.assertIn(self.collection_id, repr(self.collection))

    def test_properties(self):
        abstract = self.collection.abstract
        title = self.collection.title
        identifier = self.collection.identifier

        self.assertEqual(identifier, self.collection_id)
        self.assertIsInstance(abstract, str)
        self.assertIsInstance(title, str)
        # check that the whitespaces have been fixed
        self.assertNotIn('\n', abstract)

    def test_search(self):
        products = self.collection.search(
            start=datetime(2021, 1, 1, 0, 0, 0),
            end=datetime(2021, 1, 1, 1, 0, 0)
        )
        product_ids = [str(product) for product in products]
        expected_product_ids = [
            'MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA',
            'MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA',
            'MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA',
            'MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA'
        ]
        self.assertEqual(product_ids, expected_product_ids)
        self.assertIsInstance(products[0], Product)
