import pytest
from datetime import timedelta
from eumdac.slx_cli import (
    WaitForSuccess,
    InvalidStateTransitionError,
    CustomisationTimeoutError,
    CustomisationError,
    CustomisationProduct,
    concurrent_download,
    state_query,
    wait_for_done_customisation,
)
from eumdac.slx_cli import add_customisation
from eumdac.errors import EumdacError, FatalEumdacError

from tests.base import FakeProduct, FakeCollection, FakeCustomisation, FakeTailor, FakeStore


valid_transitions = [
    ["RUNNING", "DONE"],
    ["QUEUED", "RUNNING", "DONE"],
    ["QUEUED", "QUEUED", "QUEUED", "RUNNING", "DONE"],
    ["QUEUED", "QUEUED", "QUEUED", "RUNNING", "RUNNING", "RUNNING", "DONE", "DONE"],
]


@pytest.mark.parametrize("transitions", valid_transitions)
def test_valid_transitions(transitions):
    WaitForSuccess(
        order=MockOrder(),
        polling_interval=0,
    ).run(CustomisationProduct(FakeCustomisation(transitions), FakeProduct()))


invalid_transitions = [
    ["RUNNING", "QUEUED"],
]


@pytest.mark.parametrize("transitions", invalid_transitions)
def test_invalid_transitions(transitions):
    with pytest.raises(InvalidStateTransitionError):
        WaitForSuccess(
            order=MockOrder(),
            polling_interval=0,
        ).run(CustomisationProduct(FakeCustomisation(transitions), FakeProduct()))


from itertools import cycle

timeout_transitions = [
    cycle(["QUEUED"]),
    cycle(["RUNNING"]),
]


@pytest.mark.parametrize("transitions", timeout_transitions)
def test_timeout_raised(transitions):
    with pytest.raises(FatalEumdacError):

        def mock_add_func(product):
            return FakeCustomisation(transitions)

        products = [
            FakeProduct(),
            FakeProduct(),
            FakeProduct(),
        ]
        order = MockOrder()
        output_dir = "out"
        token = None
        # customization_add_func,
        # tailor_download_func,
        concurrent_download(
            products,
            order,
            output_dir,
            token,
            mock_add_func,
            mock_tailor_download_func,
            timeout=0.001,
        )


class FakeAdd:
    def __init__(self):
        self.exception_cnt = 0

    def func(self, product):
        if isinstance(product, tuple):
            exc, max_cnt = product
            if self.exception_cnt >= max_cnt:
                return FakeCustomisation([])
            self.exception_cnt += 1
            raise CustomisationError("Could not add customisation")
        return FakeCustomisation([])


def test_add_customisation_server_processing_limit_reached_2_times():
    output = []
    products = [
        "product",
        "product",
        ("exception", 2),
        "product",
    ]
    for x in [
        add_customisation(
            product,
            add_func=FakeAdd().func,
            order=MockOrder(),
            max_retries=3,
            wait=timedelta(seconds=0.0),
        )
        for product in products
    ]:
        output.append(x)
    expected = 4
    assert expected == len(output)


def test_add_customisation_server_processing_limit_reached_3_times_fails():
    output = []
    products = [
        "product",
        "product",
        ("exception", 3),
        "product",
    ]
    with pytest.raises(CustomisationError):
        for x in [
            add_customisation(
                product,
                add_func=FakeAdd().func,
                order=MockOrder(),
                max_retries=3,
                wait=timedelta(seconds=0.0),
            )
            for product in products
        ]:
            output.append(x)


class MockOrder:
    def __init__(self):
        pass

    def initialize(self, chain, products, output_dir):
        pass

    def __str__(self):
        return "test"

    def deserialize(self):
        return {"max_workers": 3}

    def serialize(self, d):
        pass

    def update(self, customisation_id, product_id, status=None, download_states=None):
        pass


def mock_tailor_download_func(completed_customisationproduct, output_dir, token, order_file):
    return CustomisationProduct(FakeCustomisation([]), FakeProduct()), {"test": "DOWNLOADED"}


def test_concurrent_download():
    def mock_add_func(product):
        return FakeCustomisation(["QUEUED", "RUNNING", "DONE"])

    products = [
        FakeProduct(),
        FakeProduct(),
        FakeProduct(),
    ]
    order = MockOrder()
    output_dir = "out"
    token = None
    # customization_add_func,
    # tailor_download_func,
    concurrent_download(
        products, order, output_dir, token, mock_add_func, mock_tailor_download_func
    )


eumdac_error_descriptions = [
    {
        "status": 400,
        "title": "invalid value for parameter",
        "description": "PNG (RGB) driver doesn't support 11 bands.  Must be 1 (grey) or 3 (rgb) bands",
    },
    {
        "status": 400,
        "title": "invalid value for parameter",
        "description": "The roi value can not be a list",
    },
]


@pytest.mark.parametrize("description", eumdac_error_descriptions)
def test_concurrent_download_fail_400(description):
    products = [
        FakeProduct(),
    ]
    order = MockOrder()
    output_dir = "out"
    token = None

    def mock_add_func(product):
        raise EumdacError("Test", description)

    with pytest.raises(FatalEumdacError):
        concurrent_download(
            products, order, output_dir, token, mock_add_func, mock_tailor_download_func
        )


class FakeFailCustomisation(FakeCustomisation):
    def __init__(self, logfile, cid=None):
        self.states_to_return = iter(["QUEUED", "RUNNING", "FAILED"])
        self.logfile = logfile
        self._id = cid or "foo"
        self.deleted = False


class FakeFailCustomisationProduct:
    def __init__(self, customisation, product):
        self.customisation = customisation
        self.product = product


eumdac_error_logs = [
    """
    2022-07-14 07:37:52 - PROCESSING.chain_runner[270] - INFO - Start process "fb6bdb44"
    2022-07-14 07:37:52 - PROCESSING.chain_runner[231] - INFO - WORKER: tcp://10.0.3.141:40353
    2022-07-14 07:37:52 - PROCESSING.chain_runner[232] - INFO - PID: 26
    2022-07-14 07:37:52 - PROCESSING.chain_runner[233] - INFO - backend: epct_gis_hrit
    2022-07-14 07:37:52 - PROCESSING.chain_runner[234] - INFO - user: delahoz
    2022-07-14 07:38:04 - PROCESSING.preprocessing[56] - INFO - download from https://api.eumetsat.int/data/download/collections/EO%3AEUM%3ADAT%3AMSG%3AHRSEVIRI/products/MSG4-SEVI-MSG15-0100-NA-20220601004243.155000000Z-NA is finished
    2022-07-14 07:38:07 - PROCESSING.chain_runner[401] - INFO - customisation time: 14 - process: fb6bdb44
    2022-07-14 07:38:07 - PROCESSING.chain_runner[403] - ERROR - error at preprocessing.initialise_processing[516] while initializing the customization for product(s) [MSG4-SEVI-MSG15-0100-NA-20220601004243.155000000Z-NA] and for configuration {'product': 'HRSEVIRI_HRIT', 'format': 'png_rgb'}: invalid HRIT file name: '/var/dtws/users/delahoz/workspace/EPCT_HRSEVIRI_HRIT_fb6bdb44/decompressed_data/MSG4-SEVI-MSG15-0100-NA-20220601004243.155000000Z-NA.nat'
    """,
    """
    2022-07-14 08:14:19 - PROCESSING.api[403] - INFO - Submitted process 53a71aea - FUTURE: run_chain_async-e24f66fb1ab913b7761f9ac62b4ee281
    2022-07-14 08:14:21 - PROCESSING.chain_runner[270] - INFO - Start process "53a71aea"
    2022-07-14 08:14:21 - PROCESSING.chain_runner[231] - INFO - WORKER: tcp://10.0.3.151:33526
    2022-07-14 08:14:21 - PROCESSING.chain_runner[232] - INFO - PID: 26
    2022-07-14 08:14:21 - PROCESSING.chain_runner[233] - INFO - backend: epct_gis_eps_grib2
    2022-07-14 08:14:21 - PROCESSING.chain_runner[234] - INFO - user: delahoz
    2022-07-14 08:14:39 - PROCESSING.preprocessing[56] - INFO - download from https://api.eumetsat.int/data/download/collections/EO%3AEUM%3ADAT%3AMETOP%3AAVHRRL1/products/AVHR_xxx_1B_M03_20220709215503Z_20220709233703Z_N_O_20220709233331Z is finished
    2022-07-14 08:14:50 - PROCESSING.preprocessing[523] - INFO - Processing details - product: AVHRRL1 chain-name: None chain-details: -product: AVHRRL1 -format: GRIB-2 -compression: Internal compression (HDF5 or NetCDF4)
    2022-07-14 08:14:50 - PROCESSING.preprocessing[530] - INFO - Input products: AVHR_xxx_1B_M03_20220709215503Z_20220709233703Z_N_O_20220709233331Z.nat
    2022-07-14 08:14:51 - PROCESSING.epct_gis[991] - INFO - Expected steps: ['import', 'format']
    2022-07-14 08:14:51 - PROCESSING.epct_gis[994] - INFO - Starting step "IMPORT" 1/2 ...
    2022-07-14 08:14:54 - PROCESSING.vrt[94] - INFO - Command line and its output ...
    2022-07-14 08:14:54 - PROCESSING.epct_gis[998] - INFO - ... step "IMPORT" finished!
    2022-07-14 08:14:54 - PROCESSING.epct_gis[1006] - INFO - Starting step "FORMAT" 2/2 ...
    2022-07-14 08:14:54 - PROCESSING.vrt[94] - INFO - Command line and its output ...
    2022-07-14 08:15:05 - PROCESSING.epct_gis[802] - INFO - ... step "FORMAT" finished!
    2022-07-14 08:15:05 - PROCESSING.vrt[94] - INFO - Command line and its output ...
    ERROR 6: Source dataset must have a geotransform
    2022-07-14 08:15:05 - PROCESSING.vrt[94] - INFO - Command line and its output ...
    ERROR 6: Source dataset must have a geotransform
    2022-07-14 08:15:05 - PROCESSING.chain_runner[401] - INFO - customisation time: None - process: 53a71aea
    2022-07-14 08:15:05 - PROCESSING.chain_runner[403] - ERROR - error at epct_gis.run_chain[1014] while performing the customization for product(s) [AVHR_xxx_1B_M03_20220709215503Z_20220709233703Z_N_O_20220709233331Z.nat] and for configuration {'product': 'AVHRRL1', 'format': 'grib2', 'compression': 'internal'}: INTERNAL ERROR: see Log file
    """,
]


class FakeWaitForSuccess(WaitForSuccess):
    def __init__(self, timeout=600, polling_interval=1.0, order=None):
        super().__init__(timeout=timeout, polling_interval=polling_interval, order=order)

    def pre_run(self, product, customisation_add_func, max_retries):
        return customisation_add_func(product)


@pytest.mark.parametrize("log", eumdac_error_logs)
def test_wait_for_done_fail(log):
    def mock_add_func(product):
        return FakeFailCustomisationProduct(FakeFailCustomisation(logfile=log), product)

    with pytest.raises(FatalEumdacError):
        wait_for_done_customisation(
            FakeWaitForSuccess(order=MockOrder()),
            FakeProduct(),
            customization_add_func=mock_add_func,
        )


def test_state_query():
    collection_id = "coid"
    customisation_id = "cuid"
    product_id = "pid"

    success, customisation, product = state_query(
        product_id,
        {"col_id": collection_id, "customisation": customisation_id},
        FakeTailor(),
        FakeStore(),
    )
    assert success
    assert customisation._id == customisation_id
    assert product._id == product_id
    assert product.collection._id == collection_id
