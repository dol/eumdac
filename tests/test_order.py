import pytest

from pathlib import Path
from dataclasses import asdict

from eumdac.tailor_models import Chain
from eumdac.order import (
    Order,
    new_order_filename,
    latest_order_file,
    all_order_filenames,
    highest_number_in_order_filenames,
    get_order_dir,
)
from eumdac.errors import EumdacError, FatalEumdacError

from tests.base import FakeProduct, FakeCollection, FakeCustomisation, FakeTailor

order_test_path = Path("test_order.yml")
output_dir = Path("output_dir/")

fake_chain = Chain()
fake_chain.id = "id"
fake_chain.description = "description"


@pytest.fixture(autouse=True)
def create_delete_order():
    yield

    if order_test_path.exists():
        order_test_path.unlink()


def test_order_initialization():
    assert not order_test_path.exists()

    products = [FakeProduct()]
    order = Order(order_file=order_test_path)
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )
    assert order_test_path.exists()
    assert str(order) is not None


def test_order_deserialization():
    products = [FakeProduct()]
    order = Order(order_file=order_test_path)
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )
    with order.dict_from_file() as order_dict:
        assert isinstance(order_dict, dict)
        assert "max_workers" in order_dict
        assert "output_dir" in order_dict
        assert order_dict["output_dir"] == str(output_dir.resolve())
        assert "chain" in order_dict
        assert "products_to_process" in order_dict
        for ptp in order_dict["products_to_process"].values():
            assert ptp["col_id"] is not None
            assert ptp["server_state"] == "UNSUBMITTED"
            assert ptp["customisation"] is None
    if order_test_path.exists():
        order_test_path.unlink()


def test_order_update():
    collection_id = "test_col_id"
    product_id = "test_prod_id"
    status = "test_status"
    download_states = {"test": "test_download_state"}
    query = {"test": "test_query_parameter"}
    max_workers = 12
    products = [FakeProduct(id=product_id, collection=FakeCollection(id=collection_id))]
    order = Order(order_file=order_test_path)
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=query
    )
    order.update(collection_id, product_id, status, download_states, max_workers)

    with order.dict_from_file() as order_dict:
        assert isinstance(order_dict, dict)
        assert order_dict["max_workers"] == max_workers
        assert order_dict["query"] == query
        for ptp in order_dict["products_to_process"].values():
            assert ptp["server_state"] == status
            assert ptp["download_states"] == download_states
    if order_test_path.exists():
        order_test_path.unlink()


def test_order_set_max_workers():
    collection_id = "test_col_id"
    product_id = "test_prod_id"
    max_workers = 12
    products = [FakeProduct(id=product_id, collection=FakeCollection(id=collection_id))]
    order = Order(order_file=order_test_path)
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )
    order.set_num_workers(max_workers)

    with order.dict_from_file() as order_dict:
        assert isinstance(order_dict, dict)
        assert order_dict["max_workers"] == max_workers


def test_order_remote_delete_failed():

    collection_id = "test_col_id"
    product_id = "test_prod_id"
    max_workers = 12
    products = [FakeProduct(id=product_id, collection=FakeCollection(id=collection_id))]
    order = Order(order_file=order_test_path)
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )
    with order.dict_from_file() as order_dict:
        for ptp in order_dict["products_to_process"].values():
            ptp["server_state"] = "FAILED"
    order._locked_serialize(order_dict)

    order.remote_delete_failed(FakeTailor())


def test_order_filehandling():
    path_order_dir = get_order_dir()
    assert path_order_dir.exists()

    order_filename1 = new_order_filename()
    assert not order_filename1.exists()

    order = Order(order_filename1)
    collection_id = "test_col_id"
    product_id = "test_prod_id"
    products = [FakeProduct(id=product_id, collection=FakeCollection(id=collection_id))]
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )

    assert order_filename1.exists()

    order_filename2 = new_order_filename()
    assert not order_filename2.exists()
    assert order_filename2 != order_filename1

    order = Order(order_filename2)
    collection_id = "test_col_id"
    product_id = "test_prod_id"
    products = [FakeProduct(id=product_id, collection=FakeCollection(id=collection_id))]
    order.initialize(
        fake_chain, products=products, output_dir=output_dir, file_pattern=None, query=None
    )

    assert order_filename2.exists()

    if order_filename1.exists():
        order_filename1.unlink()
    if order_filename2.exists():
        order_filename2.unlink()
