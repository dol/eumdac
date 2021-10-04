"""Module contianing the data tailor class"""
import json

import requests

from eumidas.customisation import Customisation
from eumidas.tailor_models import Filter, RegionOfInterest, Quicklook, \
                                  Chain, DataTailorCRUD


class DataTailor:
    def __init__(self, token):
        self.token = token
        self.urls = token.urls
        self.chains = DataTailorCRUD(self, Chain)
        self.filters = DataTailorCRUD(self, Filter)
        self.rois = DataTailorCRUD(self, RegionOfInterest)
        self.quicklooks = DataTailorCRUD(self, Quicklook)

        self._info = None
        self._user_info = None

    @property
    def customisations(self):
        url = self.urls.get('tailor', 'customisations')
        response = requests.get(url, auth=self.token.auth)
        response.raise_for_status()
        customisations = response.json()['data']
        return [
            Customisation.from_properties(properties, self)
            for properties in customisations
        ]

    @property
    def info(self):
        if self._info is None:
            url = self.urls.get("tailor", "info")
            auth = self.token.auth
            response = requests.get(url, auth=auth)
            response.raise_for_status()
            self._info = response.json()
        return self._info

    @property
    def user_info(self):
        if self._user_info is None:
            url = self.urls.get("tailor", "user info")
            auth = self.token.auth
            response = requests.get(url, auth=auth)
            response.raise_for_status()
            self._user_info = response.json()
        return self._user_info

    @property
    def quota(self):
        url = self.urls.get("tailor", "report quota")
        auth = self.token.auth
        response = requests.get(url, auth=auth)
        response.raise_for_status()
        return response.json()

    def get_customisation(self, cutomisation_id):
        return Customisation(cutomisation_id, self)

    def new_customisation(self, product, chain):
        customisation, = self.new_customisations([product], chain)
        return customisation

    def new_customisations(self, products, chain):
        product_paths = '|||'.join(
            self.urls.get(
                'datastore', 'download product',
                vars={
                    "product_id": product._id,
                    "collection_id": product.collection._id
                }
            )
            for product in products
        )
        params = {
            "product_paths": product_paths,
            "access_token": str(self.token)
        }
        if isinstance(chain, str):
            params['chain_name'] = chain
        else:
            params['chain_config'] = json.dumps(chain.asdict())
        response = requests.post(
            self.urls.get('tailor', 'customisations'),
            auth=self.token.auth,
            params=params
        )
        response.raise_for_status()
        customisation_ids = response.json()['data']
        return [
            self.get_customisation(customisation_id)
            for customisation_id in customisation_ids
        ]
