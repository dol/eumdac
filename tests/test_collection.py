from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.product import Product
from .base import DataServiceTestCase
from .data import CREDENTIALS, COLLECTION_ID, SEARCH_START, SEARCH_END, SEARCH_PRODUCTS


class TestCollection(DataServiceTestCase):

    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datastore = DataStore(token=self.token)
        self.collection = self.datastore.get_collection(COLLECTION_ID)

    def test_string_representation(self):
        self.assertEqual(COLLECTION_ID, str(self.collection))
        self.assertTrue(COLLECTION_ID in repr(self.collection))

    def test_properties(self):
        abstract = self.collection.abstract
        title = self.collection.title
        identifier = self.collection.identifier

        self.assertEqual(identifier, COLLECTION_ID)
        self.assertIsInstance(abstract, str)
        self.assertIsInstance(title, str)
        # check that the whitespaces have been fixed
        self.assertFalse('\n' in abstract)

    def test_search(self):
        products = self.collection.search(
            start=SEARCH_START,
            end=SEARCH_END
        )
        product_ids = [str(product) for product in products]
        self.assertEqual(product_ids, SEARCH_PRODUCTS)
        self.assertIsInstance(products[0], Product)
