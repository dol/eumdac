import fnmatch
import io
import time
import shutil
from datetime import datetime

from eumidas.token import AccessToken
from eumidas.datastore import DataStore
from eumidas.tailor_models import Chain
from eumidas.datatailor import DataTailor

from .base import DataServiceTestCase, PASSTHROUGH


class TestCustomisation(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(self.credentials)
        self.datatailor = DataTailor(self.token)

    def test_full_customisation_process(self):
        self.requests_mock.assert_all_requests_are_fired = False
        # format conversion
        chain_config = Chain(
            product="HRSEVIRI",
            format="netcdf4",
            quicklook="hrseviri_png"
        )
        # search for the last product in June 2020
        datastore = DataStore(self.token)
        hrseviri = datastore.get_collection('EO:EUM:DAT:MSG:HRSEVIRI')
        product, = hrseviri.search(end=datetime(2020, 7, 1), limit=1)

        # use context manager, to automatically delete customisations at the end even
        # if an error occurs
        with self.datatailor.new_customisation(product, chain_config) as customisation:
            timeout = 400
            tic = time.time()
            while time.time() - tic < timeout:
                if PASSTHROUGH:
                    time.sleep(5)
                if customisation.status == "DONE":
                    break
            else:
                raise TimeoutError(f"Cutomisation took longer than {timeout}s")
            # test streaming
            png_aux_xml, = fnmatch.filter(customisation.outputs, '*.png.aux.xml')
            with customisation.stream_output(png_aux_xml) as stream:
                file = io.BytesIO()
                shutil.copyfileobj(stream, file)
        expected_xml_length = 745
        self.assertEqual(file.tell(), expected_xml_length)

        # check that customisation has been removed
        delete_url = self.datatailor.urls.get("tailor", "delete")
        self.requests_mock.assert_call_count(delete_url, 1)

    # def test_properties(self):
    #    self.requests_mock.add(
    #        "POST",
    #        self.token.urls.get('token', 'token'),
    #        json={
    #            "access_token": "b070adda-00c8-36cd-bb8f-4f6a2d6661ce",
    #            "scope": "am_application_scope default",
    #            "token_type": "Bearer",
    #            "expires_in": 970
    #        }
    #    )
    #    self.requests_mock.add(
    #        "POST",
    #        self.datatailor.urls.get("tailor", "customisations"),
    #        json={'total': 1, 'data': ["63f53c99"]}
    #    )
    #    creation_time = customisation.creation_time
    #    backend = self.customisation.backend
    #    product_type = self.customisation.product_type
    #    processing_steps = self.customisation.processing_steps
    #    status = self.customisation.status
    #    progress = self.customisation.progress
    #    duration = self.customisation.duration
    #    outputs = self.customisation.outputs
    #    logfile = self.customisation.logfile

    #    self.assertIsInstance(creation_time, datetime)
    #    self.assertIsInstance(backend, str)
    #    self.assertIsInstance(product_type, str)
    #    self.assertIsInstance(processing_steps, list)
    #    self.assertIsInstance(status, str)
    #    self.assertIsInstance(progress, int)
    #    self.assertIsInstance(duration, int)
    #    self.assertIsInstance(outputs, list)
    #    self.assertIsInstance(logfile, str)

    #    # test properties update margin
    #    url = self.datatailor.urls.get(
    #        "tailor", "customisation",
    #        vars={"customisation_id": CUSTOMISATION_ID}
    #    )
    #    self.responses.assert_call_count(url, 1)
    #    self.customisation.update_margin = 0
    #    self.customisation.status
    #    self.responses.assert_call_count(url, 2)

    # def test_string_representation(self):
    #    self.assertEqual(CUSTOMISATION_ID, str(self.customisation))
    #    self.assertTrue(str(self.customisation) in repr(self.customisation))

    # def test_delete(self):
    #    self.customisation.delete()
    #    delete_url = self.datatailor.urls.get("tailor", "delete")
    #    self.responses.assert_call_count(delete_url, 1)
    #    with self.assertRaises(RuntimeError):
    #        with self.customisation.stream_output("outputfilename") as stream:
    #            stream.read()
    #    self.customisation.update_margin = 0
    #    # with self.assertRaisesRegex(RuntimeError, "Resource already deleted"):
    #    with self.assertRaises(RuntimeError):
    #        self.customisation.status
    #    with self.assertRaises(RuntimeError):
    #        self.customisation.logfile
