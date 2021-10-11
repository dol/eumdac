import requests

from eumidas.collection import Collection
from eumidas.product import Product


class DataStore:
    def __init__(self, token):
        self.token = token
        self.urls = token.urls
        self._collections = {}

    def _load_collections(self):
        if self._collections:
            return
        url = self.urls.get("datastore", "browse collections")
        response = requests.get(url, params={"format": "json"})
        response.raise_for_status()
        collection_ids = [item["title"] for item in response.json()["links"]]
        self._collections = {
            collection_id: Collection(collection_id, self) for collection_id in collection_ids
        }

    @property
    def collections(self):
        self._load_collections()
        return list(self._collections.values())

    def get_collection(self, collection_id):
        """collection factory"""
        self._load_collections()
        return self._collections[collection_id]

    def get_product(self, collection_id, product_id):
        """product factory"""
        return Product(collection_id, product_id, self)
