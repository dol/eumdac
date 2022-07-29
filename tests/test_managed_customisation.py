import pytest
from datetime import timedelta
from eumdac.slx_cli import (
    WaitForSuccess,
    InvalidStateTransitionError,
    CustomisationTimeoutError,
    CustomisationError,
    CustomisationProduct,
    concurrent_download,
)
from eumdac.slx_cli import add_customisation
from eumdac.errors import EumdacError, FatalEumdacError

class FakeCustomisation:
    def __init__(self, states_to_return, cid=None):
        self.states_to_return = iter(states_to_return)
        self.logfile = f"Fake Log: {states_to_return}"
        self._id = cid or "foo"
        self.deleted = False

    @property
    def status(self):
        return next(self.states_to_return)

    @property
    def outputs(self):
        return ["prod1.nc", "prod2.nc"]

    def delete(self):
        if not self.deleted:
            self.deleted = True
        else:
            raise CustomisationError("double deletion")


class FakeProduct:
    def __init__(self, id=None):
        self._id = id or "product"


valid_transitions = [
    ["RUNNING", "DONE"],
    ["QUEUED", "RUNNING", "DONE"],
    ["QUEUED", "QUEUED", "QUEUED", "RUNNING", "DONE"],
    ["QUEUED", "QUEUED", "QUEUED", "RUNNING", "RUNNING", "RUNNING", "DONE", "DONE"],
]


@pytest.mark.parametrize("transitions", valid_transitions)
def test_valid_transitions(transitions):
    WaitForSuccess(
        CustomisationProduct(FakeCustomisation(transitions), FakeProduct()),
        polling_interval=0,
    ).run()


invalid_transitions = [
    ["RUNNING", "QUEUED"],
]


@pytest.mark.parametrize("transitions", invalid_transitions)
def test_invalid_transitions(transitions):
    with pytest.raises(InvalidStateTransitionError):
        WaitForSuccess(
            CustomisationProduct(FakeCustomisation(transitions), FakeProduct()),
            polling_interval=0,
        ).run()


timeout_transitions = [
    ["QUEUED", "QUEUED"],
    ["RUNNING", "RUNNING"],
]


@pytest.mark.parametrize("transitions", timeout_transitions)
def test_timeout_raised(transitions):
    with pytest.raises(CustomisationTimeoutError):
        WaitForSuccess(
            CustomisationProduct(FakeCustomisation(transitions), FakeProduct()),
            timeout=0.01,
        ).run()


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
            product, add_func=FakeAdd().func, max_retries=3, wait=timedelta(seconds=0.0)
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
                max_retries=3,
                wait=timedelta(seconds=0.0),
            )
            for product in products
        ]:
            output.append(x)


def test_concurrent_download():
    class MockOrder:
        def __init__(self):
            pass

        def initialize(self, chain, products, output_dir):
            pass

        def __str__(self):
            return "test"

        def deserialize(self):
            return {}

        def serialize(self, d):
            pass

        def update(self, customisation_id, product_id, status=None, download_states=None):
            pass

    def mock_tailor_download_func(completed_customisationproduct, output_dir, token, order_file):
        return CustomisationProduct(FakeCustomisation([]), FakeProduct()), {"test": "DOWNLOADED"}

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
                "description": "PNG (RGB) driver doesn't support 11 bands.  Must be 1 (grey) or 3 (rgb) bands"
    },
    {
        "status": 400,
        "title": "invalid value for parameter",
        "description": "The roi value can not be a list"
    }
]


@pytest.mark.parametrize("description", eumdac_error_descriptions)
def test_concurrent_download_fail_400(description):
    class MockOrder:
        def __init__(self):
            pass

        def initialize(self, chain, products, output_dir):
            pass

        def __str__(self):
            return "test"

        def deserialize(self):
            return {}

        def serialize(self, d):
            pass

        def update(self, customisation_id, product_id, status=None, download_states=None):
            pass

    def mock_tailor_download_func(completed_customisationproduct, output_dir, token, order_file):
        return CustomisationProduct(FakeCustomisation([]), FakeProduct()), {"test": "DOWNLOADED"}

    def mock_add_func(product):
        raise EumdacError("Test", description)

    products = [
        FakeProduct(),
    ]
    order = MockOrder()
    output_dir = "out"
    token = None

    with pytest.raises(FatalEumdacError):
        concurrent_download(
            products, order, output_dir, token, mock_add_func, mock_tailor_download_func
        )
