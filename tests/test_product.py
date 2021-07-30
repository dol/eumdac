from datetime import datetime

from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from .base import DataServiceTestCase
from .data import CREDENTIALS, PRODUCT_ID, COLLECTION_ID, PRODUCT_MANIFEST


class TestProduct(DataServiceTestCase):

    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datastore = DataStore(token=self.token)
        self.product = self.datastore.get_product(PRODUCT_ID)

    def test_string_representation(self):
        self.assertEqual(PRODUCT_ID, str(self.product))
        self.assertTrue(str(self.product) in repr(self.product))

    def test_download_entry(self):
        with self.product.open('manifest.xml') as file:
            filename = file.name
            content = file.read()
        self.assertEqual(filename, 'manifest.xml')
        self.assertEqual(content, PRODUCT_MANIFEST)

    def test_properties(self):
        collection = self.product.collection
        self.assertEqual(str(collection), COLLECTION_ID)
        self.assertIsInstance(self.product.sensing_start, datetime)
        self.assertIsInstance(self.product.sensing_end, datetime)
        self.assertTrue(self.product.satellite.startswith('MSG'))
        self.assertEqual(self.product.instrument, 'SEVIRI')
        self.assertIsInstance(self.product.size, int)
        self.assertEqual(self.product.identifier, str(self.product))
        self.assertIn('manifest.xml', self.product.entries)
