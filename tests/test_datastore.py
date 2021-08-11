import responses

from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.endpoints import Endpoints
from eumidas.collection import Collection

from .base import DataServiceTestCase
from .data import TOKEN_VALUE, TOKEN_EXPIRES_IN, CREDENTIALS, COLLECTION_ID


class TestDataStore(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datastore = DataStore(token=self.token)

    def test_property_token(self):
        self.datastore.token = None
        self.assertIsNone(self.datastore.token)
        # token with wrong endpoints
        val_endpoints = Endpoints()
        val_endpoints.urls['DEFAULT']['api'] = "https://oapi.eumetsat.int"
        self.responses.add(
            responses.Response(
                method="POST",
                url="https://oapi.eumetsat.int/token",
                status=200,
                json={
                    "access_token": TOKEN_VALUE,
                    "scope": "am_application_scope default",
                    "token_type": "Bearer",
                    "expires_in": TOKEN_EXPIRES_IN
                }
            )
        )
        val_token = AccessToken(CREDENTIALS, endpoints=val_endpoints)
        with self.assertRaises(AssertionError):
            self.datastore.token = val_token

    def test_defaults(self):
        datastore = DataStore()
        self.assertIsNone(datastore.token)
        self.assertEqual(datastore.endpoints, Endpoints())

    def test_property_collections(self):
        collections = self.datastore.collections
        self.assertIsInstance(collections, list)
        self.assertIn(COLLECTION_ID, map(str, collections))
        self.assertIsInstance(collections[0], Collection)
