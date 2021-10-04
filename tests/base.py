import unittest
import re
import pickle
import os
import gzip
import zlib

import responses


CONSUMER_KEY = os.getenv("CONSUMER_KEY", 'pewh0CiBQ5Gl8BX7K2i8vww9tsr0')
CONSUMER_SECRET = os.getenv("CONSUMER_SECRET", 'cP58wJbenKRPaK9RKA8ODPxHmkw1')

# different modes
# RECORD -> record all calls
RECORD = os.getenv("RECORD") is not None
# PASSTHROUGH -> check if previously recorded requests are still representative
PASSTHROUGH = (
    os.getenv("CONSUMER_KEY") is not None and
    os.getenv("CONSUMER_SECRET") is not None
)
if RECORD and not PASSTHROUGH:
    raise RuntimeError("Recording requires credentials!")

http_methods = [
    'GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'CONNECT',
    'OPTIONS', 'TRACE', 'PATCH'
]


class ReplayResponse(responses.Response):
    def __init__(self, request, response, stream=False,
                 match_headers_keys=None):
        self._request = request
        self._response = response
        super().__init__(
            request.method,
            request.url,
            body=response.content,
            status=response.status_code,
            headers=response.headers,
            stream=stream
        )
        if "gzip" in response.headers.get("Content-Encoding", ''):
            self.body = self._gzip_compress(self.body)

    @staticmethod
    def _gzip_compress(data):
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


class ReplayResponsesTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recordpath = '{0}/data/{1}.{2}.pickle.gz'.format(
            os.path.dirname(__file__),
            cls.__module__.split('.')[-1],
            cls.__name__
        )
        cls.requests_mock = responses.RequestsMock()
        if RECORD:
            cls._records = {}
        else:
            with gzip.open(cls.recordpath) as file:
                cls._records = pickle.load(file)

    def setUp(self):
        if RECORD:
            url = re.compile('.*')
            for method in http_methods:
                self.requests_mock.add(
                    responses.PassthroughResponse(method, url)
                )
            self.requests_mock.assert_all_requests_are_fired = False
        else:
            calls = self._records.get(self.record_key, responses.CallList())
            for request, response in calls:
                replay = ReplayResponse(request, response)
                if PASSTHROUGH:
                    replay.passthrough = True
                self.requests_mock.add(replay)
            self.requests_mock.assert_all_requests_are_fired = True
        self.addCleanup(self.requests_mock.reset)
        self.requests_mock.start()
        self.addCleanup(self.requests_mock.stop)

    def tearDown(self):
        if RECORD:
            self._records[self.record_key] = self.requests_mock.calls._calls

    @classmethod
    def tearDownClass(cls):
        if RECORD:
            with gzip.open(cls.recordpath, mode='wb') as file:
                pickle.dump(cls._records, file)

    @property
    def record_key(self):
        return self._testMethodName


class DataServiceTestCase(ReplayResponsesTestCase):
    credentials = (CONSUMER_KEY, CONSUMER_SECRET)
