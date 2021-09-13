import zlib
import unittest

import requests
import responses

from .data import mocked_responses


class DataServiceResponse(responses.Response):
    def __init__(self, request, response):
        self._request_args = request
        self._response_args = response
        _request = requests.Request(**request).prepare()
        super().__init__(
            _request.method,
            _request.url,
            **response
        )
        self._request = _request
        content_encoding = response.get('headers', {}) \
                                   .get("Content-Encoding", '')
        if "gzip" in content_encoding:
            self.body = self._gzip_compress(self.body)

    def matches(self, request):
        if not self._headers_matches(request.headers):
            return False, "Headers do not match"
        if not self._bodydata_matches(request.body):
            return False, "Body dos not match"
        return super().matches(request)

    def _headers_matches(self, headers):
        required = self._request_args.get("headers", {})
        for key, value in required.items():
            received_value = headers.get(key, '')
            if value != received_value:
                return False
        return True

    def _bodydata_matches(self, body, **kwargs):
        if body != self._request.body:
            return False
        return True

    @staticmethod
    def _gzip_compress(data):
        """generate a gzip file with compressed data"""
        if hasattr(data, 'read'):
            data = data.read()
        if isinstance(data, str):
            data = data.encode()
        # window size flag, +25 to +31 include a basic gzip
        # header and trailing checksum
        wbits = 28
        compressor = zlib.compressobj(wbits=wbits)
        compressed_chunks = [
            compressor.compress(data),
            compressor.flush()
        ]
        return b''.join(compressed_chunks)


class DataServiceTestCase(unittest.TestCase):
    responses = responses.RequestsMock(
        assert_all_requests_are_fired=False
    )
    mocked_responses = [
        DataServiceResponse(**options)
        for options in mocked_responses
    ]

    @classmethod
    def setUpClass(cls):
        cls.responses.start()

    @classmethod
    def tearDownClass(cls):
        cls.responses.stop()

    def setUp(self):
        for mocked_response in self.mocked_responses:
            self.responses.add(mocked_response)
        self.addCleanup(self.responses.reset)
