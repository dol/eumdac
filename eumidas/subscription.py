import time

import requests


class Subscription:
    update_margin = 5  # seconds

    def __init__(self, subscription_id, datastore):
        self._id = subscription_id
        self.datastore = datastore
        # lazy load properties
        self._last_update = 0
        self._properties = {}

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    def __eq__(self, other):
        return isinstance(other, Subscription) and self._id == other._id

    def _update_properties(self):
        now = time.time()
        expired = now - self._last_update > self.update_margin
        if expired:
            url = self.datastore.urls.get(
                "datastore", "subscription", vars={"subscription_id": self._id}
            )
            response = requests.get(url, auth=self.datastore.token.auth)
            response.raise_for_status()
            self._properties = response.json()
            self._last_update = now

    @property
    def url(self):
        self._update_properties()
        return self._properties["url"]

    @property
    def collection(self):
        self._update_properties()
        collection_id = self._properties["collectionId"]
        return self.datastore.get_collection(collection_id)

    @property
    def area_of_interesst(self):
        self._update_properties()
        return self._properties["aoi"]

    @property
    def status(self):
        self._update_properties()
        return self._properties["status"]

    def delete(self):
        url = self.datastore.urls.get(
            "datastore", "subscription", vars={"subscription_id": self._id}
        )
        response = requests.delete(url, auth=self.datastore.token.auth)
        response.raise_for_status()
