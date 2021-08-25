from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.collection import Collection

from .base import DataServiceTestCase
from .data import CREDENTIALS, COLLECTION_ID


class TestDataStore(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datastore = DataStore(token=self.token)

    def test_property_collections(self):
        collections = self.datastore.collections
        self.assertIsInstance(collections, list)
        self.assertIn(COLLECTION_ID, map(str, collections))
        self.assertIsInstance(collections[0], Collection)
