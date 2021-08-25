from contextlib import suppress
from datetime import datetime

from eumidas.token import AccessToken
from eumidas.datatailor import DataTailor

from .base import DataServiceTestCase
from .data import CREDENTIALS, CUSTOMISATION_ID, CUSTOMISATION_OUTPUT_DATA


class TestCustomisation(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = AccessToken(CREDENTIALS)
        self.datatailor = DataTailor(self.token)
        self.customisation = self.datatailor.get_customisation(CUSTOMISATION_ID)

    def test_properties(self):
        creation_time = self.customisation.creation_time
        backend = self.customisation.backend
        product_type = self.customisation.product_type
        processing_steps = self.customisation.processing_steps
        status = self.customisation.status
        progress = self.customisation.progress
        duration = self.customisation.duration
        outputs = self.customisation.outputs
        logfile = self.customisation.logfile

        self.assertIsInstance(creation_time, datetime)
        self.assertIsInstance(backend, str)
        self.assertIsInstance(product_type, str)
        self.assertIsInstance(processing_steps, list)
        self.assertIsInstance(status, str)
        self.assertIsInstance(progress, int)
        self.assertIsInstance(duration, int)
        self.assertIsInstance(outputs, list)
        self.assertIsInstance(logfile, str)

        # test properties update margin
        url = self.datatailor.urls.get("tailor", "customisations")
        url += f"/{CUSTOMISATION_ID}"
        self.responses.assert_call_count(url, 1)
        self.customisation.update_margin = 0
        self.customisation.status
        self.responses.assert_call_count(url, 2)

    def test_string_representation(self):
        self.assertEqual(CUSTOMISATION_ID, str(self.customisation))
        self.assertTrue(str(self.customisation) in repr(self.customisation))

    def test_stream_output(self):
        output, = self.customisation.outputs
        with self.customisation.stream_output(output) as stream:
            content = stream.read()
        self.assertEqual(content, CUSTOMISATION_OUTPUT_DATA)
        with self.assertRaises(ValueError):
            with self.customisation.stream_output('xyz.nc') as stream:
                content = stream.read()

    def test_delete(self):
        self.customisation.delete()
        delete_url = self.datatailor.urls.get("tailor", "delete")
        self.responses.assert_call_count(delete_url, 1)
        with self.assertRaises(RuntimeError):
            with self.customisation.stream_output("outputfilename") as stream:
                stream.read()
        self.customisation.update_margin = 0
        # with self.assertRaisesRegex(RuntimeError, "Resource already deleted"):
        with self.assertRaises(RuntimeError):
            self.customisation.status
        with self.assertRaises(RuntimeError):
            self.customisation.logfile

    def test_context(self):
        with suppress(RuntimeError):
            with self.customisation:
                # do something that fails
                raise RuntimeError
        delete_url = self.datatailor.urls.get("tailor", "delete")
        self.responses.assert_call_count(delete_url, 1)
