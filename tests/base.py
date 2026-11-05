import gzip
import io
import os
import pickle
import re
import unittest
import urllib
import zlib
from base64 import b64encode
from contextlib import contextmanager
from types import SimpleNamespace

import responses
from requests.auth import AuthBase
from responses import matchers

from eumdac.auth import Creds
from eumdac.token import OAuth2Token

EUMDAC_USER = os.getenv("EUMDAC_USER")
EUMDAC_PW = os.getenv("EUMDAC_PW")
CONSUMER_KEY = os.getenv("CONSUMER_KEY")
CONSUMER_SECRET = os.getenv("CONSUMER_SECRET")

# different modes
# INTEGRATION_TESTING -> Targets real OPE endpoints + record all calls
INTEGRATION_TESTING = os.getenv("INTEGRATION_TESTING")

if INTEGRATION_TESTING and not (EUMDAC_USER and EUMDAC_PW and CONSUMER_KEY and CONSUMER_SECRET):
    raise RuntimeError("Integration testing requires credentials!")

http_methods = [
    "GET",
    "HEAD",
    "POST",
    "PUT",
    "DELETE",
    "CONNECT",
    "OPTIONS",
    "TRACE",
    "PATCH",
]

# Authentication is performed against CAS. It must use the real requests
# transport so that Set-Cookie headers are processed by requests.Session.
CAS_URL = "https://user.eumetsat.int"

# Match every URL except the CAS host. CAS requests must not be handled by
# responses.PassthroughResponse because that can prevent requests.Session from
# extracting cookies from Set-Cookie headers.
NON_CAS_URL = re.compile(r"^(?!https?://user\.eumetsat\.int(?:/|$)).*$")


def _same_length_replacement(match: re.Match[bytes]) -> bytes:
    """Replace a matched secret while preserving the original byte length."""
    return b"x" * len(match.group(0))


def _sanitize_pickled_data(
    pickled: bytes,
    credentials: tuple[str | None, str | None] | None = None,
) -> bytes:
    """
    Remove secrets from pickled request records without changing their size.

    Pickle opcodes contain length information for strings and bytes. Replacing
    secrets with values of a different length can make the resulting pickle
    invalid. Every replacement in this function therefore has exactly the
    same length as the matched data.
    """
    if credentials:
        consumer_key, consumer_secret = credentials

        if consumer_key and consumer_secret:
            sensitive = b64encode(f"{consumer_key}:{consumer_secret}".encode())
            pickled = pickled.replace(
                sensitive,
                b"x" * len(sensitive),
            )

            plain_sensitive = f"{consumer_key}:{consumer_secret}".encode()
            pickled = pickled.replace(
                plain_sensitive,
                b"x" * len(plain_sensitive),
            )

    # Match the complete Authorization header value, including the token.
    # The replacement has exactly the same length as the original match.
    pickled = re.sub(
        rb"(?i)Bearer[ \t]+[A-Za-z0-9._~+/=-]+",
        _same_length_replacement,
        pickled,
    )

    return pickled


class ReplayResponse(responses.Response):
    def __init__(self, request, response):
        self._request = request
        self._response = response
        parsed_url = urllib.parse.urlparse(request.url)

        super().__init__(
            request.method,
            request.url,
            body=response.content,
            status=response.status_code,
            headers=response.headers,
            match=[matchers.query_string_matcher(parsed_url.query)],
        )

        if "gzip" in response.headers.get("Content-Encoding", ""):
            self.body = self._gzip_compress(self.body)

    @staticmethod
    def _gzip_compress(data):
        if hasattr(data, "read"):
            data = data.read()

        if isinstance(data, str):
            data = data.encode()

        # Window size flag, +25 to +31 include a basic gzip
        # header and trailing checksum.
        wbits = 28
        compressor = zlib.compressobj(wbits=wbits)
        compressed_chunks = [
            compressor.compress(data),
            compressor.flush(),
        ]
        return b"".join(compressed_chunks)


class ReplayResponsesTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if INTEGRATION_TESTING:
            cls.prepare_integration_test()

        cls.recordpath = "{}/data/{}.{}.pickle.gz".format(
            os.path.dirname(__file__),
            cls.__module__.split(".")[-1],
            cls.__name__,
        )

        cls.requests_mock = responses.RequestsMock()

        if INTEGRATION_TESTING:
            cls._records = {}
        else:
            with gzip.open(cls.recordpath) as file:
                cls._records = pickle.load(file)

    def setUp(self):
        if INTEGRATION_TESTING:
            self.oauth2token = OAuth2Token().set_credentials(self.credentials_v2)

            # Do not record the oauth2 flow
            self.requests_mock.add_passthru(CAS_URL)

            # Register catch-all passthrough responses only for non-CAS URLs.
            # The negative lookahead prevents these registrations from
            # intercepting requests to user.eumetsat.int.
            for method in http_methods:
                self.requests_mock.add(responses.PassthroughResponse(method, NON_CAS_URL))

            self.requests_mock.assert_all_requests_are_fired = False
            self.requests_mock.response_callback = self._record_streaming_response_body
        else:
            self.oauth2token = FakeOAuth2Token()
            calls = self._records.get(
                self.record_key,
                responses.CallList(),
            )

            for request, response in calls:
                replay = ReplayResponse(request, response)
                self.requests_mock.add(replay)

            self.requests_mock.assert_all_requests_are_fired = True

        self.addCleanup(self.requests_mock.reset)
        self.requests_mock.start()
        self.addCleanup(self.requests_mock.stop)

    def tearDown(self):
        if INTEGRATION_TESTING:
            calls = list(self.requests_mock.calls)

            if calls:
                self._records[self.record_key] = calls

    @classmethod
    def tearDownClass(cls):
        if INTEGRATION_TESTING:
            pickled = pickle.dumps(cls._records)

            credentials = getattr(cls, "credentials_v1", None)
            pickled = _sanitize_pickled_data(pickled, credentials)

            with gzip.open(cls.recordpath, mode="wb") as file:
                file.write(pickled)

    @property
    def record_key(self):
        return self._testMethodName

    @staticmethod
    def _record_streaming_response_body(response):
        if not response.raw.closed:
            content = response.content
            response.raw = io.BytesIO(content)

        return response

    @classmethod
    def prepare_integration_test(cls):
        """This method can be used to check preconditions for integration tests."""


class DataServiceTestCase(ReplayResponsesTestCase):
    # In unit mode the env vars are unset and every HTTP call is replayed, so
    # placeholder strings keep requests from warning about non-string
    # credentials (an error in Requests 3.0). Integration mode is guaranteed
    # real values by the RuntimeError guard above.
    credentials_v1 = (
        CONSUMER_KEY or "unit-test-consumer-key",
        CONSUMER_SECRET or "unit-test-consumer-secret",
    )

    credentials_v2 = Creds(
        EUMDAC_USER,
        EUMDAC_PW,
    )


class FakeProduct:
    def __init__(self, id=None, collection=None):
        self._id = id or "product"
        self.collection = collection or FakeCollection()

    @property
    def md5(self):
        return None


class FakeCollection:
    def __init__(self, id=None, search_options=None):
        self._id = id or "collection"
        self.search_options = search_options
        self.datastore = FakeStore()


class FakeCustomisation:
    def __init__(self, states_to_return, cid=None):
        self.states_to_return = iter(states_to_return)
        self.logfile = f"Fake Log: {states_to_return}"
        self._id = cid or "test"
        self.deleted = False

    @property
    def status(self):
        return next(self.states_to_return)

    @property
    def outputs(self):
        return ["prod1.nc", "prod2.nc"]

    def kill(self):
        pass

    def delete(self):
        if not self.deleted:
            self.deleted = True
        else:
            from eumdac.errors import CustomisationError

            raise CustomisationError("double deletion")

    @contextmanager
    def stream_output_iter_content(self, output, chunks=0):
        yield [bytes("test", "utf-8")]


class FakeTailor:
    def __init__(self):
        self.user_info = {
            "username": "test",
        }
        self.quota = {
            "data": {
                "test": {
                    "space_usage_percentage": 95,
                }
            }
        }

    def get_customisation(self, id):
        return FakeCustomisation(
            ["QUEUED", "RUNNING", "DONE"],
            cid=id,
        )

    def new_customisation(self, product, chain):
        return FakeCustomisation(
            ["QUEUED", "RUNNING", "DONE"],
            cid=None,
        )


class FakeStore:
    def get_product(self, col_id, p_id):
        return FakeProduct(
            id=p_id,
            collection=FakeCollection(id=col_id),
        )

    def get_product_from_search_feature(self, col_id, feature):
        return FakeProduct(
            id=feature["id"],
            collection=FakeCollection(id=col_id),
        )


class _FakeBearerAuth(AuthBase):
    def __init__(self, token: str):
        self.token = token

    def __call__(self, request):
        request.headers["Authorization"] = f"Bearer {self.token}"
        return request


class FakeOAuth2Token:
    def __init__(self, access_token: str = "fake-access-token", creds=None, urls=None):
        from eumdac.token import URLs  # real URLs, so token.urls.get(...) works

        self.access_token = access_token
        self.urls = urls or URLs()
        self.manager = SimpleNamespace(
            update_token=lambda: SimpleNamespace(access_token=self.access_token)
        )

    def __str__(self) -> str:
        return self.access_token

    @property
    def auth(self) -> AuthBase:
        return _FakeBearerAuth(self.access_token)
