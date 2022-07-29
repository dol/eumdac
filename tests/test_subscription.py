import unittest
import time

from eumdac import AccessToken
from eumdac import DataStore
from eumdac.subscription import Subscription
from eumdac.collection import Collection

from .base import DataServiceTestCase, INTEGRATION_TESTING


class TestSubscription(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(self.credentials)
        self.datastore = DataStore(token=self.token)

    def test_creation_and_deletion(self):
        server_url = "https://www.example.com/listener"
        collection_id = "EO:EUM:DAT:METOP:AVHRRL1"
        aoi = "POLYGON (( -180.0 -60.0, 180.0 -60.0, 180.0  60.0, -180.0  60.0, -180.0 -60.0 ))"
        collection = self.datastore.get_collection(collection_id)
        subscription = self.datastore.new_subscription(collection, server_url, area_of_interest=aoi)

        self.assertEqual(collection, subscription.collection)
        subscription_id = str(subscription)
        _subscription = self.datastore.get_subscription(subscription_id)

        self.assertEqual(_subscription, subscription)
        self.assertIn(subscription, self.datastore.subscriptions)

        subscription.delete()

    @unittest.skipIf(INTEGRATION_TESTING, "Not doing any request!")
    def test_properties(self):
        # mock collections
        self.datastore._collections["EO:EUM:DAT:METOP:AVHRRL1"] = Collection(
            "EO:EUM:DAT:METOP:AVHRRL1", self.datastore
        )
        subscription_id = "46c6fdab-c9e1-4d90-a1ad-74b5e96538c9"
        subscription = Subscription(subscription_id, self.datastore)
        subscription._properties = {
            "url": "https://www.example.com/listener",
            "collectionId": "EO:EUM:DAT:METOP:AVHRRL1",
            "aoi": (
                "POLYGON (( -180.0 -60.0, 180.0 -60.0, 180.0  60.0, -180.0  60.0, -180.0 -60.0 ))"
            ),
            "attempt": 5,
            "delay": 300,
            "hasInitialDelay": False,
            "status": "ACTIVE",
        }
        subscription._last_update = time.time()
        self.assertIsInstance(subscription.url, str)
        self.assertIsInstance(subscription.collection, Collection)
        self.assertIsInstance(subscription.area_of_interest, str)
        self.assertIsInstance(subscription.status, str)

    @unittest.skipIf(INTEGRATION_TESTING, "Not doing any request!")
    def test_string_representation(self):
        subscription_id = "46c6fdab-c9e1-4d90-a1ad-74b5e96538c9"
        subscription = Subscription(subscription_id, self.datastore)
        self.assertEqual(subscription_id, str(subscription))
        self.assertIn(subscription_id, repr(subscription))
