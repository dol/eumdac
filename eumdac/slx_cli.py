"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | (-p <product_id>)...) --output_dir=<out_dir> [--chain=<chain>]
    slx_dt --resume=<order_name> --output_dir=<out_dir>
    slx_dt --resume-latest --output_dir=<out_dir>
    slx_dt --repeat=<order_name> --output_dir=<out_dir>
    slx_dt --status=<order_name>
    slx_dt --list-orders

Options:
  -h --help     Show this screen.
  --version     Show version.
  -c <collection_id> --collection=<collection_id>
  -p <product_id> --product=<product_id>
  --chain=<chain>
  -o <out_dir> --output_dir=<out_dir>
  -r <order_name> --resume=<order_name>
  --repeat=<order_name>
  --resume-latest
  --status=<order_name>
  -l --list-orders
"""
import concurrent
import os
import random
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
    if args["--list-orders"]:
        filenames = list(all_order_filenames())
        print(f"Found {len(filenames)} order(s)")
        for filename in filenames:
            print(f"\t{filename.stem}")
        sys.exit(0)

    status_order_name = args["--status"]
    if status_order_name:
        order_file = get_order_dir() / Path(f"{status_order_name}.yml")
        status(order_file)
        sys.exit(0)

    resume_order_name = args["--resume"]
    repeat_order_name = args["--repeat"]
    output_dir = Path(args["--output_dir"])
    output_dir.mkdir(exist_ok=True)
    token = eumdac.AccessToken(load_credentials(None))
    datatailor = eumdac.DataTailor(token)

    if resume_order_name:
        order_file = get_order_dir() / Path(f"{resume_order_name}.yml")
        resume(order_file, token, output_dir)
        sys.exit(0)
    if repeat_order_name:
        order_file = get_order_dir() / Path(f"{repeat_order_name}.yml")
        repeat(order_file, token, output_dir)
        sys.exit(0)

    if args["--resume-latest"]:
        filenames = list(all_order_filenames())
        if len(filenames) > 0:
            order_file = latest_order_file()
            print(f"Resuming {Path(order_file).stem}")
            resume(order_file, token, output_dir)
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

        initialize_order_file(new_order_filename(),chain, products, output_dir)

        customisation_futures = []
        download_states_futures = []

        failed_customisations = []
        succeeded_customisations = []

        succeeded_downloads = []
        failed_downloads = []

        server_state_executor = ThreadPoolExecutor(max_workers=3)
        client_state_executor = ThreadPoolExecutor(max_workers=3)
        for product in products:
            customisation_futures.append(
                server_state_executor.submit(
                    wait_for_done_customisation, datatailor, product, chain
                )
            )

        while customisation_futures:
            done_concurrent_futures = []
            not_done_concurrent_futures = customisation_futures
            try:
                (
                    done_concurrent_futures,
                    not_done_concurrent_futures,
                ) = concurrent.futures.wait(
                    customisation_futures,
                    return_when=concurrent.futures.FIRST_COMPLETED,
                    timeout=None,
                )
                for future in done_concurrent_futures:
                    customisation_futures.remove(future)
            except concurrent.futures.TimeoutError:
                # TODO: handle global timeout for all customisations
                pass

            # at this point done_concurrent_futures contain all finished customisations
            # now check if they failed and submit a task to download the result if success
            for done_future in done_concurrent_futures:
                try:
                    completed_customisation = done_future.result()
                except CustomisationTimeoutError as te:
                    logger.error(f"{completed_customisation} timed out: {te}")
                    failed_customisations.append(completed_customisation)
                    continue
                except Exception as exc:
                    logger.error(f"{completed_customisation} failed: {exc}")
                    failed_customisations.append(completed_customisation)
                    continue

                logger.info(
                    f"{completed_customisation} processed and ready to download."
                )

                # submit to client_state_executor
                download_states_futures.append(
                    client_state_executor.submit(
                        tailor_download, completed_customisation, output_dir, token
                    )
                )

        while download_states_futures:
            done_download_states_futures = []
            not_done_download_states_futures = []
            try:
                (
                    done_download_states_futures,
                    not_done_download_states_futures,
                ) = concurrent.futures.wait(download_states_futures)
                for future in done_download_states_futures:
                    download_states_futures.remove(future)
            except concurrent.futures.TimeoutError:
                # TODO: handle global timeout for all customisations
                pass

            handle_done_downloaded_futures(
                done_download_states_futures, succeeded_downloads, failed_downloads
            )
        handle_done_downloaded_futures(
            done_download_states_futures, succeeded_downloads, failed_downloads
        )

    else:
        # plain download
        output_dir.mkdir(exist_ok=True)
        download(datastore, products, output_dir)


def handle_done_downloaded_futures(
    download_states_futures, succeeded_downloads, failed_downloads
):
    for current_download_states_future in download_states_futures:
        try:
            (
                current_customisation,
                state_result_tuples,
            ) = current_download_states_future.result()
            # TODO: write states and outputs
            succeeded_downloads.append(current_customisation)
            current_customisation.delete()
        except Exception as exc:
            logger.error(f"{current_download_states_future} failed. {exc}")
            failed_downloads.append(current_customisation)  # ?
            current_customisation.delete()
            continue


def wait_for_done_customisation(datatailor, product, chain):
    customisation = add_customisation(
        product, add_func=lambda x: datatailor.new_customisation(x, chain)
    )
    WaitForSuccess(customisation).run()
    return customisation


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


def tailor_download(customisation, output_dir, token):
    results = customisation.outputs

    # Download all the output files into the output path
    states = {result: "OUTSTANDING" for result in results}
    for result in results:
        logger.info("Downloading " + os.path.basename(result))
        url = "https://api.eumetsat.int/epcs/download?path=" + result
        # TODO: We use requests here directly. Can we use API somehow?
        response = requests.get(url, headers={"Authorization": f"Bearer {token}"})
        output = output_dir
        if response.status_code == 200:
            product_path = os.path.join(output, os.path.basename(result))
            with open(product_path, "wb") as prod_obj:
                prod_obj.write(response.content)
            logger.info(f"{os.path.basename(result)} has been downloaded.")
            states[result] = "DOWNLOADED"
        else:
            logger.error(
                f"{os.path.basename(result)} couldn't be downloaded: {response}"
            )
    return customisation, zip(states, results)


def process_customisation(wait_for_success_custs, download_func=tailor_download):
    future_to_cust = {
        executor.submit(cust.run): cust for cust in wait_for_success_custs
    }
    logger.info(f"Scheduling to process {len(future_to_cust)} products")
    completed_futures = concurrent.futures.as_completed(future_to_cust)

    for future in completed_futures:
        wait_for_success_cust = future_to_cust[future]

    return ret


#  def process_customizations(chain, products, token, output_dir, order_file):
#  datatailor = eumdac.DataTailor(token)
#  products_new = list(products)
#  products_handled = []
#  managed_customisations = []
#  remaining_retries = 5

#  print(f"Processing {len(products_new)} products")
#  print(f"using options:")
#  chain_dict = chain.asdict()
#  max_strlen = len(max(chain_dict.keys(), key=len))
#  for k, v in chain_dict.items():
#  if not k.startswith('_') and v is not None:
#  leading_column_text = f"{k.ljust(max_strlen)}:"
#  print(f"{leading_column_text}\t{v}")

#  # start all customisations
#  while len(products_new) > 0 and remaining_retries > 0:
#  products_new = [x for x in products_new if x not in products_handled]
#  if len(products_new) > 0:
#  current_product = products_new[0]
#  try:
#  products_handled.append(current_product)
#  managed_customisation = ManagedCustomisation(
#  chain,
#  output_dir,
#  token,
#  current_product,
#  order_file,
#  )
#  managed_customisations.append(managed_customisation)
#  managed_customisation.start()
#  print(
#  f"Started customisation {customisation} "
#  f"({len(managed_customisations)} / {len(products)})"
#  )
#  except EumdacError as exc:
#  # if we already started customisations, wait for a random one
#  if len(managed_customisations) > 0:
#  random.choice(managed_customisations).join()
#  else:
#  remaining_retries -= 1
#  if remaining_retries < 1:
#  print("Error retry limit reached")
#  time.sleep(5)
#  # wait for all customisations to finish
#  for managed_customisation in managed_customisations:
#  managed_customisation.join()


def initialize_order_file(order_file, chain, products, output_dir):
    with order_file.open("w") as orf:
        yaml.dump(
            {
                "output_dir": str(output_dir.resolve()),
                "chain": chain.asdict(),
                "products_to_process": {
                    p._id: {
                        "col_id": p.collection._id,
                        "state": "UNPROCESSED",
                        "customisation": None,
                    }
                    for p in products
                },
            },
            orf,
        )


def update_order_file(
    order_file, customisation_id, product_id, status, download_states=None
):
    with open_locked(order_file, "r+") as orf:
        order = yaml.safe_load(orf)
        order["products_to_process"][product_id]["state"] = status
        if download_states:
            order["products_to_process"][product_id][
                "download_states"
            ] = download_states
        order["products_to_process"][product_id]["customisation"] = customisation_id
        orf.seek(0)
        orf.truncate()
        yaml.dump(order, orf)


@contextmanager
def open_locked(filename, mode):
    """open a file that is locked by fcntl, so that only one process / thread can
    access it at a time"""
    try:
        locks = open_locked.locks
    except AttributeError:
        open_locked.locks = defaultdict(lambda: threading.Lock())
        locks = open_locked.locks

    lock = locks[Path(filename).resolve()]

    with open(filename, mode, encoding="utf8") as fobj:
        with lock:
            yield fobj


def repeat(order_file, token, output_dir):
    with order_file.open("r") as orf:
        order = yaml.safe_load(orf)
    datastore = eumdac.DataStore(token)
    chain = Chain(**order["chain"])
    products = []
    for p_id, p_info in order["products_to_process"].items():
        products.append(datastore.get_product(p_info["col_id"], p_id))
        # TODO: use new process_customizations
    #  process_customizations(chain, products, token, output_dir, order_file)


def resume(order_file, token, output_dir):
    initial_state_lookup = {
        "UNPROCESSED": "UNPROCESSED",
        "QUEUED": "QUEUED",
        "RUNNING": "RUNNING",
        "DONE": "DONE",
        "DOWNLOADED": "DOWNLOADED",
        "DOWNLOAD_ERROR": "DONE",
        "KILLED": "UNPROCESSED",
        "FAILED": "UNPROCESSED",
    }

    with order_file.open("r") as orf:
        order = yaml.safe_load(orf)
    datastore = eumdac.DataStore(token)
    chain = Chain(**order["chain"])
    datatailor = eumdac.DataTailor(token)
    customisations = []
    for p_id, p_info in order["products_to_process"].items():
        resume_state = initial_state_lookup[state]
        # TODO: create customisation
        customisation = WaitForSuccess(customisation)
        if resume_state in ["DOWNLOAD_ERROR"]:
            for result_file, download_state in p_info["download_states"]:
                if not (output_dir / result_file).exists():
                    pass

        customisations.append(customisation)
    process_customizations(customisations)


def status(order_file):
    with order_file.open("r") as orf:
        order = yaml.safe_load(orf)

    pid_max_len = len(max(order["products_to_process"].keys(), key=len))
    for p_id, p_info in order["products_to_process"].items():
        p_id_str = f"{p_id}".ljust(pid_max_len)
        print(f"{p_id_str}:\t{p_info['state']}")


State = namedtuple("State", "name log")


class WaitForSuccess:
    def __init__(
        self,
        customisation,  # customisation has to exist on server
        timeout=600,
        polling_interval=1.0,
    ):
        super().__init__()
        self.customisation = customisation
        self.state = State("QUEUED", self.get_latest_log())
        self.terminated = False
        self._state_transitions = {
            "QUEUED": ["QUEUED", "RUNNING", "DONE"],
            "RUNNING": ["RUNNING", "DONE"],
            "DONE": [],
        }
        self.timeout = timeout
        self.state_timer = None
        self.timeout_condition = threading.Condition()
        self.windup_timer()
        self.polling_interval = polling_interval

    def __str__(self):
        return f"ManagedCustomisation({str(self.customisation)})"

    def run(self):
        while not self.terminated:
            self.step()
            with self.timeout_condition:
                timeout = self.timeout_condition.wait(self.polling_interval)
                if timeout:
                    raise CustomisationTimeoutError(
                        f"{self.customisation._id} timed out"
                    )

    def step(self):
        if self.state.name in ["QUEUED", "RUNNING"]:
            self.transition(self.customisation.status)
            return
        if self.state.name == "DONE":
            if self.state_timer:
                self.state_timer.cancel()
            self.terminated = True
            return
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
            return self.customisation.logfile
        except UnableToGetCustomisationError:
            return "Unable to get logs"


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
