"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | (-p <product_id>)...) --output_dir=<out_dir> [--chain=<chain>]
    slx_dt resume <order_name>
    slx_dt resume-latest
    slx_dt repeat <order_name>
    slx_dt status <order_name>
    slx_dt list-orders

Options:
  -h --help     Show this screen.
  --version     Show version.
  -c <collection_id> --collection=<collection_id>
  -p <product_id> --product=<product_id>
  --chain=<chain>
  -o <out_dir> --output_dir=<out_dir>
  -r <order_name> --resume=<order_name>
  repeat <order_name>
  resume <order_name>
  resume-latest
  --status=<order_name>
  -l --list-orders
"""
import concurrent
import os
import re
import requests
import shutil
import sys
import threading
import time
import yaml

from collections import defaultdict, namedtuple
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

from loguru import logger
from dateutil.parser import parse
from docopt import docopt

import eumdac

from eumdac.cli import get_config_dir
from eumdac.cli import load_credentials
from eumdac.collection import Collection
from eumdac.errors import (
    EumdacError,
    DataTailorError,
    CustomisationError,
    UnableToGetCustomisationError,
)
from eumdac.product import Product
from eumdac.tailor_models import Chain


def main():
    logger.info("Eumdac start")
    args = docopt(__doc__)
    if args["list-orders"]:
        filenames = list(all_order_filenames())
        print(f"Found {len(filenames)} order(s)")
        for filename in filenames:
            print(f"\t{filename.stem}")
        sys.exit(0)

    status_order_name = args["status"]
    if status_order_name:
        order_file = get_order_dir() / Path(f"{status_order_name}.yml")
        status(order_file)
        sys.exit(0)

    resume_order_name = args["resume"]
    repeat_order_name = args["repeat"]

    output_dir = None
    if args["--output_dir"]:
        output_dir = Path(args["--output_dir"])
        output_dir.mkdir(exist_ok=True)

    token = eumdac.AccessToken(load_credentials(None))
    datatailor = eumdac.DataTailor(token)

    if resume_order_name:
        order = Order(get_order_dir() / Path(f"{resume_order_name}.yml"))
        resume(order, token, output_dir)
        sys.exit(0)
    if repeat_order_name:
        order = Order(get_order_dir() / Path(f"{resume_order_name}.yml"))
        repeat(order, token, output_dir)
        sys.exit(0)

    if args["resume-latest"]:
        filenames = list(all_order_filenames())
        if len(filenames) > 0:
            order = Order(latest_order_file())
            print(f"Resuming {order}")
            resume(order, token, output_dir)
            sys.exit(0)
        else:
            print("No order file found.")
            sys.exit(0)

    collection_id = args["--collection"]
    product_ids = args["--product"]
    start = args["<start>"]
    stop = args["<stop>"]

    datastore = eumdac.DataStore(token)
    collection = datastore.get_collection(collection_id)

    if all((start, stop)):
        try:
            # TODO: currently using parse, as it can parse a lot of formats
            start = parse(start)
            stop = parse(stop)
            products = collection.search(dtstart=start, dtend=stop)
        except TypeError:
            logger.error("Please provide valid start and stop time")
            sys.exit(1)
    else:
        products = [datastore.get_product(collection_id, p_id) for p_id in product_ids]

    if args["--chain"]:
        chain = Path(args["--chain"])
        with chain.open("r", encoding="utf8") as file:
            chain = yaml.safe_load(file)
        chain = Chain(**chain)

        order_file = new_order_filename()
        order = Order(order_file)
        order.initialize(chain, products, output_dir)
        concurrent_download(
            products,
            order,
            output_dir,
            token,
            customization_add_func=lambda x: datatailor.new_customisation(x, chain),
            tailor_download_func=tailor_download,
        )
    else:
        # plain download
        output_dir.mkdir(exist_ok=True)
        download(datastore, products, output_dir)


def concurrent_download(
    products,
    order,
    output_dir,
    token,
    customization_add_func,
    tailor_download_func,
):
    customisationproduct_futures = []

    failed_customisations = []

    server_state_executor = ThreadPoolExecutor(max_workers=3)
    for product in products:
        customisationproduct_futures.append(
            server_state_executor.submit(
                wait_for_done_customisation,
                product,
                order,
                customization_add_func=customization_add_func,
            )
        )

    while customisationproduct_futures:
        done_concurrent_futures = []
        not_done_concurrent_futures = customisationproduct_futures
        try:
            (
                done_concurrent_futures,
                not_done_concurrent_futures,
            ) = concurrent.futures.wait(
                customisationproduct_futures,
                return_when=concurrent.futures.FIRST_COMPLETED,
                timeout=None,
            )
            for future in done_concurrent_futures:
                customisationproduct_futures.remove(future)
        except concurrent.futures.TimeoutError:
            # TODO: handle global timeout for all customisations
            pass

        # at this point done_concurrent_futures contain all finished customisations
        # now check if they failed and submit a task to download the result if success
        for done_future in done_concurrent_futures:
            try:
                completed_customisationproduct = done_future.result()
            except CustomisationTimeoutError as te:
                logger.error(f"{completed_customisationproduct} timed out: {te}")
                failed_customisations.append(completed_customisationproduct)
                continue
            except Exception as exc:
                logger.error(f"{done_future} failed: {exc}")
                failed_customisations.append(done_future)
                continue

            if completed_customisationproduct:
                logger.info(
                    f"{completed_customisationproduct} processed and ready to download."
                )

                # the following might be better handled in a thread
                final_customisationproduct, download_states = tailor_download_func(
                    completed_customisationproduct, output_dir, token, order
                )

                # delete serverside customisation on success
                if "DOWNLOAD_ERROR" not in download_states.values():
                    logger.info(
                        f"{completed_customisationproduct} downloaded successfully. Deleting customisation."
                    )
                    final_customisationproduct.customisation.delete()
                else:
                    logger.warning(
                        f"{completed_customisationproduct} download failed. Keeping customisation."
                    )
            else:
                logger.warning(
                    f"Serverside failure. Maximum retries reached. Aborting."
                )


def wait_for_done_customisation(product, order, customization_add_func, max_retries=10):
    retries = max_retries
    customisation = add_customisation(
        product,
        add_func=customization_add_func,
        max_retries=max_retries,
    )
    if customisation:
        while retries > 0:
            try:
                result = CustomisationProduct(customisation, product)
                WaitForSuccess(result, order=order).run()
                return result
            except FailedStateTransitionError as fste:
                messages = list(fste.find_lines("ERROR"))

                error_message = ""
                if len(messages) > 0:
                    error_message = "\n".join(messages)
                logger.error(f" {fste}: {error_message}. {retries} retries remaining")
                retries -= 1
                continue
    else:
        logger.error(f"Could not create customisation for {product}")


def add_customisation(product, add_func, max_retries=10, wait=timedelta(seconds=5.0)):
    if not product:
        return
    retries = 0
    while True:
        if retries >= max_retries:
            raise CustomisationError(
                f"Could not add customisation after {retries} retries"
            )
        try:
            return add_func(product)
            retries = 0
        except (CustomisationError, DataTailorError):
            retries += 1
            logger.warning(f"Could not create customisation. Retry: {retries}")
            time.sleep(wait.total_seconds())


def get_order_dir():
    order_dir = get_config_dir() / "orders"
    order_dir.mkdir(exist_ok=True, parents=True)
    return order_dir


def highest_number_in_order_filenames(file_paths):
    number_pattern = re.compile(r".*#([\d]+).yml")
    order_numbers = [int(number_pattern.findall(fname.name)[0]) for fname in file_paths]
    return max(order_numbers)


def highest_prefix_in_order_filenames(file_paths):
    return max([fpath.stem.split("#")[0] for fpath in file_paths])


def all_order_filenames(prefix=""):
    order_dir = get_order_dir()
    glob = f"*.yml"
    if len(prefix) > 0:
        glob = f"{prefix}#*.yml"

    return order_dir.glob(glob)


def latest_order_file():
    filepaths = all_order_filenames()
    prefix = highest_prefix_in_order_filenames(filepaths)
    filepaths = all_order_filenames(prefix)
    number = highest_number_in_order_filenames(filepaths)
    return get_order_dir() / Path(f"{prefix}#{number:04d}.yml")


def new_order_filename():
    order_prefix = f"{datetime.now().strftime('%Y-%m-%d')}"

    all_filenames = list(all_order_filenames(order_prefix))

    if len(all_filenames) < 1:
        return get_order_dir() / Path(f"{order_prefix}#{1:04d}.yml")

    highest_existing_number = highest_number_in_order_filenames(all_filenames)

    return get_order_dir() / Path(
        f"{order_prefix}#{int(highest_existing_number)+1:04d}.yml"
    )


def tailor_download(customisationproduct, output_dir, token, order):
    customisation = customisationproduct.customisation
    results = customisation.outputs

    # Download all the output files into the output path
    download_states = {result: "OUTSTANDING" for result in results}
    order.update(
        customisation._id,
        customisationproduct.product._id,
        status=None,
        download_states=download_states,
    )
    for result in results:
        download_states[result] = "DOWNLOAD_ERROR"
        try:
            output = output_dir
            product_path = os.path.join(output, os.path.basename(result))
            if os.path.isfile(product_path):
                logger.info(f"Skipping download. File exists: {product_path}")
                download_states[result] = "DOWNLOADED"
            else:
                logger.info("Downloading " + os.path.basename(result))
                url = "https://api.eumetsat.int/epcs/download?path=" + result
                # TODO: We use requests here directly. Can we use API somehow?
                response = requests.get(
                    url, headers={"Authorization": f"Bearer {token}"}
                )
                if response.status_code == 200:

                    with open(product_path, "wb") as prod_obj:
                        prod_obj.write(response.content)
                    logger.info(f"{os.path.basename(result)} has been downloaded.")
                    download_states[result] = "DOWNLOADED"
                else:
                    logger.error(
                        f"{os.path.basename(result)} couldn't be downloaded: {response}"
                    )
        except Exception as exc:
            logger.error(f"Error while downloading: {exc}")

        order.update(
            customisation._id,
            customisationproduct.product._id,
            status=None,
            download_states=download_states,
        )

    return customisationproduct, download_states


def repeat(order, token, output_dir=None):
    order_dict = order.deserialize()
    if not output_dir:
        output_dir = order_dict["output_dir"]

    datastore = eumdac.DataStore(token)
    datatailor = eumdac.DataTailor(token)
    chain = Chain(**order_dict["chain"])
    products = []
    for p_id, p_info in order_dict["products_to_process"].items():
        products.append(datastore.get_product(p_info["col_id"], p_id))

    concurrent_download(
        products,
        order,
        output_dir,
        token,
        customization_add_func=lambda x: datatailor.new_customisation(x, chain),
        tailor_download_func=tailor_download,
    )


def state_query(p_id, p_info, datatailor, datastore):
    product = datastore.get_product(p_info["col_id"], p_id)
    customisation_id = p_info["customisation"]
    customisation = datatailor.get_customisation(customisation_id)
    success = False
    try:
        _ = customisation.status
        success = True
    except (CustomisationError, CustomisationTimeoutError) as ce:
        logger.warning(f"Could not restore customisation for {customisation_id}: {ce}")
        try:
            if customisation:
                customisation.delete()
        except:
            pass

    return success, customisation, product


def resume(order, token, output_dir=None):
    order_dict = order.deserialize()
    if not output_dir:
        output_dir = order_dict["output_dir"]

    datastore = eumdac.DataStore(token)
    chain = Chain(**order_dict["chain"])
    datatailor = eumdac.DataTailor(token)

    # handle existing customisations
    customisations = []
    products_to_resume = []
    products_to_repeat = []

    # query all customisation states
    state_query_executor = ThreadPoolExecutor()
    success_customisation_product_futures = []
    for p_id, p_info in order_dict["products_to_process"].items():
        success_customisation_product_futures.append(
            state_query_executor.submit(
                state_query, p_id, p_info, datatailor, datastore
            )
        )

    done_success_customisation_product_futures, _ = concurrent.futures.wait(
        success_customisation_product_futures,
        return_when=concurrent.futures.ALL_COMPLETED,
    )
    for (
        done_success_customisation_product_future
    ) in done_success_customisation_product_futures:
        (
            success,
            customisation,
            product,
        ) = done_success_customisation_product_future.result()
        if success:
            customisations.append(customisation)
            products_to_resume.append(product)
        else:
            products_to_repeat.append(product)

    if len(customisations) > 0:

        def get_customisation(product):
            result = customisations[get_customisation.cnt]
            if get_customisation.cnt < len(customisations):
                get_customisation.cnt += 1
            return result

        get_customisation.cnt = 0

        concurrent_download(
            products_to_resume,
            order,
            output_dir,
            token,
            customization_add_func=get_customisation,
            tailor_download_func=tailor_download,
        )
    if len(products_to_repeat) > 0:
        concurrent_download(
            products_to_repeat,
            order,
            output_dir,
            token,
            customization_add_func=lambda x: datatailor.new_customisation(x, chain),
            tailor_download_func=tailor_download,
        )


def status(order):
    order_dict = order.deserialize()

    pid_max_len = len(max(order_dict["products_to_process"].keys(), key=len))
    for p_id, p_info in order_dict["products_to_process"].items():
        p_id_str = f"{p_id}".ljust(pid_max_len)
        print(f"{p_id_str}:\t{p_info['server_state']}")


State = namedtuple("State", "name log")


class CustomisationProduct:
    def __init__(self, customisation, product):
        self.customisation = customisation
        self.product = product


class Order:
    def __init__(self, order_file):
        self._order_file = order_file
        self._lock = threading.Lock()

    def initialize(self, chain, products, output_dir):
        self._chain = chain
        self._products = products
        self._output_dir = output_dir
        with self._lock:
            with self._order_file.open("w") as orf:
                yaml.dump(
                    {
                        "output_dir": str(output_dir.resolve()),
                        "chain": chain.asdict(),
                        "products_to_process": {
                            p._id: {
                                "col_id": p.collection._id,
                                "server_state": "UNPROCESSED",
                                "customisation": None,
                            }
                            for p in products
                        },
                    },
                    orf,
                )

    def __str__(self):
        return Path(self._order_file).stem

    def deserialize(self):
        with self._order_file.open("r") as orf:
            return yaml.safe_load(orf)

    def serialize(self, order_dict):
        with self._lock:
            with self._order_file.open("w") as orf:
                yaml.dump(order_dict, orf)

    def update(self, customisation_id, product_id, status=None, download_states=None):
        order = self.deserialize()
        if status:
            order["products_to_process"][product_id]["server_state"] = status
        if download_states:
            order["products_to_process"][product_id][
                "download_states"
            ] = download_states
        order["products_to_process"][product_id]["customisation"] = customisation_id
        self.serialize(order)


class WaitForSuccess:
    def __init__(
        self,
        customisationproduct,  # customisation has to exist on server
        timeout=600,
        polling_interval=1.0,
        order=None,
    ):
        super().__init__()
        self.customisationproduct = customisationproduct
        self.state = State("QUEUED", self.get_latest_log())
        self.terminated = False
        self.failed = False
        self._state_transitions = {
            "QUEUED": ["QUEUED", "RUNNING", "DONE", "FAILED"],
            "RUNNING": ["RUNNING", "DONE", "FAILED"],
            "DONE": [],
        }
        self.timeout = timeout
        self.state_timer = None
        self.timeout_condition = threading.Condition()
        self.windup_timer()
        self.polling_interval = polling_interval
        self.order = order

    def __str__(self):
        return f"ManagedCustomisation({str(self.customisationproduct)})"

    def run(self):
        while not self.terminated:
            self.step()
            with self.timeout_condition:
                timeout = self.timeout_condition.wait(self.polling_interval)
                if timeout:
                    raise CustomisationTimeoutError(
                        f"{self.customisationproduct.customisation._id} timed out"
                    )

    def step(self):
        if self.state.name in ["QUEUED", "RUNNING"]:
            self.transition(self.customisationproduct.customisation.status)
            return

        self.terminated = self.state.name == "DONE"
        self.failed = self.state.name == "FAILED"
        if self.terminated:
            if self.state_timer:
                self.state_timer.cancel()
            return
        if self.failed:
            raise FailedStateTransitionError(
                f"Server state is: {self.state.name}", faillog=self.get_latest_log()
            )

        if self.state.name not in self._state_transitions.keys():
            self.state_timer.cancel()
            raise InvalidStateTransitionError(
                "Unexpected State: {self.state.name})",
                old_state=self.state,
                new_state=State(self.state.name, self.get_latest_log()),
            )

    def transition(self, new_state, extra_info={}):
        if self.state.name != new_state:
            logger.info(f"{self}: State change: {self.state.name} -> {new_state}")
        if new_state not in self._state_transitions[self.state.name]:
            self.state_timer.cancel()
            raise InvalidStateTransitionError(
                f"Tried to transition from state {self.state} to {new_state}, "
                "which is not expected",
                old_state=self.state,
                new_state=State(new_state, self.get_latest_log()),
            )
        if self.state.name != new_state:
            if self.state_timer:
                self.state_timer.cancel()
            self.windup_timer()
            self.state = State(new_state, self.get_latest_log())
            if self.order:
                self.order.update(
                    self.customisationproduct.customisation._id,
                    self.customisationproduct.product._id,
                    self.state.name,
                )

    def windup_timer(self):
        if self.state_timer:
            self.state_timer.cancel()
        self.state_timer = threading.Timer(self.timeout, self.on_timeout)
        self.state_timer.start()

    def on_timeout(self):
        with self.timeout_condition:
            self.timeout_condition.notify_all()

    def get_latest_log(self):
        try:
            return self.customisationproduct.customisation.logfile
        except UnableToGetCustomisationError:
            return "Unable to get logs"


class FailedStateTransitionError(Exception):
    def __init__(self, msg, faillog):
        self.faillog = faillog
        super().__init__(msg)

    def find_lines(self, search_string):
        if self.faillog:
            for l in self.faillog.splitlines():
                if search_string in l:
                    result_text = l.split(" - ")[-1]
                    yield result_text


class InvalidStateTransitionError(Exception):
    def __init__(self, msg, old_state, new_state):
        self.old_state = old_state
        self.new_state = new_state
        super().__init__(msg)


class CustomisationTimeoutError(Exception):
    pass


def download(datastore, products, output_dir):
    for product in products:
        for entry in product.entries:
            download_product(product, entry, output_dir)


def download_product(product, entry, output_dir) -> None:
    with product.open(entry=entry) as fsrc:
        output = output_dir / fsrc.name
        if output.is_file():
            print(f"Skip {fsrc.name} it already exists")
        else:
            print(f"Downloading {fsrc.name}")
            tmp = output_dir / (fsrc.name + ".tmp")
            with tmp.open(mode="wb") as fdst:
                # note: currently, there is no content-length header
                # in the data store http response, so it is not simple to
                # build a progress bar. In case it is added in future,
                # just check fsrc.getheader("Content-Length")
                shutil.copyfileobj(fsrc, fdst)
            tmp.rename(output)


if __name__ == "__main__":
    main()
