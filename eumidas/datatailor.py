"""Module contianing the data tailor class"""
from eumidas.endpoints import Endpoints
from eumidas.customisation import Customisation


class DataTailor:
    def __init__(self, token, endpoints=None):
        self.endpoints = endpoints or Endpoints()
        self.token = token

    @property
    def token(self):
        return self._token

    @token.setter
    def token(self, token):
        assert token.endpoints == self.endpoints, "Incompatible token endpoint!"
        self._token = token

    @property
    def customisations(self):
        customisations = self.endpoints.datatailor \
                             .customisations_list_all(self.token)
        return [
            Customisation(properties.pop("id"), self, properties=properties)
            for properties in customisations
        ]

    def get_customisation(self, cutomisation_id):
        return Customisation(cutomisation_id, self)

    def new_customisations(self, products, chain):
        product_ids = [str(product) for product in products]
        if isinstance(chain, str):
            chain_config = None
            chain_name = chain
        else:
            chain_config = chain
            chain_name = None
        customisation_ids = self.endpoints.datatailor.customisations_create_new(
            self.token,
            product_ids,
            chain_config=chain_config,
            chain_name=chain_name
        )
        return [
            self.get_customisation(customisation_id)
            for customisation_id in customisation_ids
        ]
