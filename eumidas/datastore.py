from eumidas.collection import Collection
from eumidas.product import Product
from eumidas.endpoints import Endpoints


class DataStore:
    def __init__(self, token=None, endpoints=None):
        self.endpoints = endpoints or Endpoints()
        self.token = token
        collection_ids = self.endpoints.datastore.browse_list_collections()
        self._collections = {
            collection_id: Collection(collection_id, self)
            for collection_id in collection_ids
        }

    @property
    def token(self):
        return self._token

    @token.setter
    def token(self, token):
        if token is not None:
            assert token.endpoints == self.endpoints, "Incompatible token endpoint!"
        self._token = token

    @property
    def collections(self):
        return list(self._collections.values())

    def get_collection(self, collection_id):
        """collection factory"""
        return self._collections[collection_id]

    def get_product(self, product_id):
        """product factory"""
        return Product(product_id, self)
