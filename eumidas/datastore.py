import requests

from eumidas.collection import Collection
from eumidas.product import Product
from eumidas.subscription import Subscription


class DataStore:
    def __init__(self, token):
        self.token = token
        self.urls = token.urls
        self._collections = {}
        self._subscriptions = {}

    def _load_collections(self):
        if self._collections:
            return
        url = self.urls.get("datastore", "browse collections")
        response = requests.get(url, params={"format": "json"}, auth=self.token.auth)
        response.raise_for_status()
        collection_ids = [item["title"] for item in response.json()["links"]]
        self._collections = {
            collection_id: Collection(collection_id, self) for collection_id in collection_ids
        }

    @property
    def collections(self):
        self._load_collections()
        return list(self._collections.values())

    @property
    def subscriptions(self):
        url = self.urls.get("datastore", "subscriptions")
        response = requests.get(url, auth=self.token.auth)
        response.raise_for_status()
        return [Subscription(properties["uuid"], self) for properties in response.json()]

    def get_collection(self, collection_id):
        """collection factory"""
        self._load_collections()
        try:
            return self._collections[collection_id]
        except KeyError as error:
            collection_ids = list(self._collections.keys())
            raise KeyError(f"unknown collection {collection_id}") from error

    def get_product(self, collection_id, product_id):
        """product factory"""
        return Product(collection_id, product_id, self)

    def get_subscription(self, subscription_id):
        """subscription factory"""
        return Subscription(subscription_id, self)

    def new_subscription(self, collection, url, area_of_interest=None):
        """create new subscription"""
        parameters = {"collectionId": collection._id, "url": url}
        if area_of_interest is not None:
            parameters["aoi"] = area_of_interest
        subscriptions_url = self.urls.get("datastore", "subscriptions")
        response = requests.post(subscriptions_url, json=parameters, auth=self.token.auth)
        response.raise_for_status()
        subscription_id = response.json()
        return Subscription(subscription_id, self)
