import responses
from unittest.mock import patch

from eumidas.token import AccessToken
from eumidas.datatailor import DataTailor
from eumidas.endpoints import Endpoints
from eumidas.customisation import Customisation

from .base import DataServiceTestCase
from .data import TOKEN_VALUE, TOKEN_EXPIRES_IN, CREDENTIALS, CUSTOMISATION_USER, \
                  CUSTOMISATION_OUTPUT_FILENAME, CUSTOMISATION_ID, CUSTOMISATION_CHAIN, \
                  PRODUCT_ID


class TestDataTailor(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datatailor = DataTailor(self.token)

    def test_property_token(self):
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
            self.datatailor.token = val_token

    def test_defaults(self):
        datatailor = DataTailor(self.token)
        self.assertEqual(datatailor.endpoints, Endpoints())

    def test_property_customisations(self):
        customisations = self.datatailor.customisations
        self.assertIsInstance(customisations, list)
        with patch.object(self.datatailor.endpoints.datatailor,
                          "customisations_list_all") as mock:
            mock.return_value = [
                {
                    "user_id": CUSTOMISATION_USER,
                    "creation_time": "20210810T142328Z",
                    "backend_id": "epct_gis_msg",
                    "product_id": "HRSEVIRI",
                    "required_processing_steps": [
                        "format"
                    ],
                    "status": "DONE",
                    "progress": 100,
                    "processing_duration": 47,
                    "output_products": [CUSTOMISATION_OUTPUT_FILENAME],
                    "id": CUSTOMISATION_ID
                }
            ]
            customisations = self.datatailor.customisations
        self.assertIsInstance(customisations[0], Customisation)

    def test_create_customisation(self):
        customisation, = self.datatailor.new_customisations(
            [PRODUCT_ID], CUSTOMISATION_CHAIN
        )
        self.assertIsInstance(customisation, Customisation)
