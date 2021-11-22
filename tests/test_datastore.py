from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.collection import Collection

from .base import DataServiceTestCase


class TestDataStore(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(self.credentials)
        self.datastore = DataStore(token=self.token)

    def test_property_collections(self):
        collections = self.datastore.collections
        self.assertIsInstance(collections, list)
        self.assertIn("EO:EUM:DAT:MSG:HRSEVIRI", map(str, collections))
        self.assertIsInstance(collections[0], Collection)

    def test_unkonwn_collection_error(self):
        collection_id = "AB:CDE:FGH:IJK:LMNOPQ"
        with self.assertRaisesRegex(KeyError, f"unknown collection {collection_id}"):
            self.datastore.get_collection(collection_id)

    def test_property_subscriptions(self):
        subscriptions = self.datastore.subscriptions
        self.assertIsInstance(subscriptions, list)
