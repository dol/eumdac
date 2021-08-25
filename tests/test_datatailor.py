import responses

from eumidas.token import AccessToken
from eumidas.datatailor import DataTailor
from eumidas.customisation import Customisation
from eumidas.tailor_models import Chain, Filter, RegionOfInterest, Quicklook

from .base import DataServiceTestCase
from .data import CREDENTIALS, CUSTOMISATION_USER, CUSTOMISATION_OUTPUT_FILENAME, \
                  CUSTOMISATION_ID, CUSTOMISATION_CHAIN, PRODUCT_ID, USERNAME


class TestDataTailor(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datatailor = DataTailor(self.token)

    def test_property_customisations(self):
        customisations = self.datatailor.customisations
        self.assertIsInstance(customisations, list)
        data = [{
            "user_id": CUSTOMISATION_USER,
            "creation_time": "20210810T142328Z",
            "backend_id": "epct_gis_msg",
            "product_id": "HRSEVIRI",
            "required_processing_steps": ["format"],
            "status": "DONE",
            "progress": 100,
            "processing_duration": 47,
            "output_products": [CUSTOMISATION_OUTPUT_FILENAME],
            "id": CUSTOMISATION_ID
        }]
        url = self.datatailor.urls.get('tailor', 'customisations')
        self.responses.replace(responses.GET, url, json={'data': data})
        customisations = self.datatailor.customisations
        self.assertIsInstance(customisations[0], Customisation)

    def test_property_info(self):
        info = self.datatailor.info
        self.assertIn("epct_version", info)

    def test_property_user_info(self):
        user_info = self.datatailor.user_info
        self.assertEqual(USERNAME, user_info['username'])

    def test_property_quota(self):
        quota = self.datatailor.quota
        self.assertIsInstance(quota, dict)

    def test_create_customisation(self):
        chain = Chain(**CUSTOMISATION_CHAIN)
        customisation = self.datatailor.new_customisation(
            PRODUCT_ID, chain
        )
        self.assertIsInstance(customisation, Customisation)

    def test_chain_crud(self):
        url = self.datatailor.chains.url
        chain = Chain(
            id="hrseviri_native_to_netcdf4",
            name="Native to netCDF4",
            description="Convert a SEVIRI Native product to netCDF4",
            product="HRSEVIRI",
            format="netcdf4"
        )
        chains_data = [
            {
                'id': 'natural_color_disc', 'product': 'HRSEVIRI', 'format': 'geotiff',
                'name': 'Natural color disc', 'filter': 'hrseviri_natural_color'
            },
            {
                'id': 'projection_plate_carree_quicklook', 'product': 'HRSEVIRI',
                'format': 'geotiff', 'name': 'Projection Plate-Carree with quick-look',
                'projection': 'geographic', 'roi': 'western_europe',
                'filter': 'hrseviri_natural_color',
                'quicklook': {
                    'stretch_method': 'min_max', 'format': 'png_rgb',
                    'filter': 'hrseviri_natural_color', 'x_size': 500
                }
            },
            chain.asdict()
        ]
        self.responses.add(responses.POST, url)
        self.responses.add(responses.GET, url + "?product=HRSEVIRI", json={"data": chains_data})
        self.responses.add(responses.GET, url + f"/{chain.id}", json=chain.asdict())
        self.responses.add(responses.DELETE, url + f"/{chain.id}")

        self.datatailor.chains.create(chain)
        self.responses.assert_call_count(url, 1)

        chains = self.datatailor.chains.search(product='HRSEVIRI')
        self.assertEqual(len(chains), len(chains_data))
        self.assertIsInstance(chains[0], Chain)

        chain_ = self.datatailor.chains.read(chain.id)
        self.assertEqual(chain_, chain)

        self.datatailor.chains.delete(chain)
        self.responses.assert_call_count(url + f"/{chain.id}", 2)

    def test_filter_crud(self):
        url = self.datatailor.filters.url
        fltr = Filter(
            id="hrseviri_water_vapour",
            product="HRSEVIRI",
            bands=['channel_9', 'channel_10'],
            name="Water Vapour"
        )
        fltr_edited = Filter(
            id="hrseviri_water_vapour",
            product="HRSEVIRI",
            bands=['channel_9'],
            name="Water Vapour"
        )
        filters_data = [
            {
                'id': 'hrseviri_natural_color', 'bands': ['channel_3', 'channel_2', 'channel_1'],
                'name': 'Natural color', 'product': 'HRSEVIRI'
            },
            fltr.asdict()
        ]
        self.responses.add(responses.POST, url)
        self.responses.add(responses.GET, url + "?product=HRSEVIRI", json={"data": filters_data})
        self.responses.add(responses.GET, url + f"/{fltr.id}", json=fltr.asdict())
        self.responses.add(responses.PUT, url + f"/{fltr.id}", json=fltr_edited.asdict())
        self.responses.add(responses.DELETE, url + f"/{fltr.id}")

        self.datatailor.filters.create(fltr)
        self.responses.assert_call_count(url, 1)

        filters = self.datatailor.filters.search(product='HRSEVIRI')
        self.assertEqual(len(filters), len(filters_data))
        self.assertIsInstance(filters[0], Filter)

        fltr_ = self.datatailor.filters.read(fltr.id)
        self.assertEqual(fltr_, fltr)

        fltr_ = self.datatailor.filters.update(fltr_edited)

        self.datatailor.filters.delete(fltr)
        self.responses.assert_call_count(url + f"/{fltr.id}", 3)

    def test_roi_crud(self):
        url = self.datatailor.rois.url
        roi = RegionOfInterest(
            id='deutschland',
            name='Deutschland',
            NSWE=[54.983104, 47.302488, 5.988658, 15.016996]
        )
        self.responses.add(responses.POST, url)
        self.responses.add(responses.GET, url + f"/{roi.id}", json=roi.asdict())
        self.responses.add(responses.DELETE, url + f"/{roi.id}")

        self.datatailor.rois.create(roi)
        self.responses.assert_call_count(url, 1)

        roi_ = self.datatailor.rois.read(roi.id)
        self.assertEqual(roi_, roi)

        self.datatailor.rois.delete(roi)
        self.responses.assert_call_count(url + f"/{roi.id}", 2)

    def test_quicklook_crud(self):
        url = self.datatailor.quicklooks.url
        quicklook = Quicklook(
            id='hrseviri_wv_jpeg',
            name='HRSEVIRI Water Vapour',
            resample_method='cubic',
            stretch_method='min_max',
            product='HRSEVIRI',
            format='jpeg_rgb',
            filter=Filter(
                bands=['channel_11', 'channel_10', 'channel_9']
            )
        )
        self.responses.add(responses.POST, url)
        self.responses.add(responses.GET, url + f"/{quicklook.id}", json=quicklook.asdict())
        self.responses.add(responses.DELETE, url + f"/{quicklook.id}")

        self.datatailor.quicklooks.create(quicklook)
        self.responses.assert_call_count(url, 1)

        quicklook_ = self.datatailor.quicklooks.read(quicklook.id)
        self.assertEqual(quicklook_, quicklook)

        self.datatailor.quicklooks.delete(quicklook)
        self.responses.assert_call_count(url + f"/{quicklook.id}", 2)
