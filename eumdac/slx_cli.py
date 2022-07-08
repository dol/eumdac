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

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from loguru import logger
from dateutil.parser import parse
from docopt import docopt

import eumdac

from eumdac.cli import get_config_dir
from eumdac.cli import load_credentials
from eumdac.collection import Collection
from eumdac.errors import EumdacError, DataTailorError, CustomisationError, UnableToGetCustomisationError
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

        order_file = new_order_filename()
        initialize_order_file(order_file, chain, products)
        managed_customisations = [
            ManagedCustomisation(chain, output_dir, token, p, order_file)
            for p in products
        ]
        process_customizations(managed_customisations)
    else:
        # plain download
        output_dir.mkdir(exist_ok=True)
        download(datastore, products, output_dir)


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


def process_customizations(managed_customisations, max_workers=10):
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        retries = 0
        future_to_cust = {
            executor.submit(cust.run): cust for cust in managed_customisations
        }
        while True:
            logger.info(f"Scheduling to process {len(future_to_cust)} products")
            completed_futures = concurrent.futures.as_completed(future_to_cust)

            futures_to_retry = {}
            for future in completed_futures:
                managed_customisation = future_to_cust[future]

                try:
                    future.result()
                except (CustomisationError, DataTailorError):
                    # TODO: Is this catch too broad??
                    # communication can fail for customization creation
                    # (in datatailor) or while accessing customization status
                    # Customization limit reached -> try again
                    logger.info("Retrying {managed_customisation}")
                    futures_to_retry[
                        executor.submit(managed_customisation.run)
                    ] = managed_customisation
                except Exception as exc:
                    # TODO: retry here?
                    logger.error(f"{managed_customisation} failed. {exc}")
                    continue
                if managed_customisation.exit_state != "DOWNLOADED":
                    # TODO: retry here?
                    logger.error(
                        f"{managed_customisation} no success: "
                        f"{managed_customisation.exit_state}"
                    )
                    continue
                logger.info(f"{managed_customisation} success.")
            if futures_to_retry:
                if retries < 3:
                    future_to_cust = futures_to_retry
                    retries += 1
                else:
                    logger.error("Maximum number of retries reached: Giving up.")
                    break
            else:
                break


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


def initialize_order_file(order_file, chain, products):
    with order_file.open("w") as orf:
        yaml.dump(
            {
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
        customisation = ManagedCustomisation(chain=chain, output_dir=output_dir, token=token, product=product,
                                        order_file=order_file, initial_state=resume_state)
        if resume_state in ['DOWNLOAD_ERROR']:
            for result_file, download_state in p_info["download_states"]:
                if not (output_dir / result_file).exists():


        customisations.append(customisation)
    process_customizations(customisations)

def status(order_file):
    with order_file.open("r") as orf:
        order = yaml.safe_load(orf)

    pid_max_len = len(max(order["products_to_process"].keys(), key=len))
    for p_id, p_info in order["products_to_process"].items():
        p_id_str = f"{p_id}".ljust(pid_max_len)
        print(f"{p_id_str}:\t{p_info['state']}")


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
    return states


class ManagedCustomisation:
    def __init__(
        self,
        chain,
        output_dir,
        token,
        product,
        order_file,
        initial_state="UNPROCESSED",
    ):
        self._chain = chain
        self._token = token
        self._output_dir = output_dir
        self._product = product
        self._order_file = order_file
        self.log = ""
        super().__init__()
        self._state = initial_state
        self.exit_state = "INVALID"
        self._state_transitions = {
            "UNPROCESSED": ["QUEUED", "FAILED"],
            "QUEUED": ["QUEUED", "RUNNING", "INACTIVE", "KILLED", "FAILED"],
            "RUNNING": ["RUNNING", "INACTIVE", "DONE", "FAILED", "KILLED"],
            "DONE": ["DOWNLOADED", "DOWNLOAD_ERROR"],
            "DOWNLOADED": ["BREAK"],
            "DOWNLOAD_ERROR": ["BREAK"],
            "KILLED": ["BREAK"],
            "FAILED": ["BREAK"],
            "BREAK": [],
        }

    def __str__(self):
        return f"ManagedCustomisation({self._product})"

    def run(self):
        while True:
            if self._state == "UNPROCESSED":
                self.unprocessed_behaviour()
            if self._state == "QUEUED":
                self.queued_behaviour()
            if self._state == "RUNNING":
                self.running_behaviour()
            if self._state == "DONE":
                self.done_behaviour()
            if self._state == "DOWNLOADED":
                self.downloaded_behaviour()
            if self._state == "DOWNLOAD_ERROR":
                self.download_error_behaviour()
            if self._state == "KILLED":
                self.killed_behaviour()
            if self._state == "FAILED":
                self.failed_behaviour()
            if self._state == "BREAK":
                break
            if self._state not in self._state_transitions.keys():
                self.exit_state = f"INVALID_STATE: {self._state}"
                break

    def unprocessed_behaviour(self):
        logger.info(f"Starting {self._product}")
        datatailor = eumdac.DataTailor(self._token)
        self._customisation = datatailor.new_customisation(self._product, self._chain)
        self.transition("QUEUED")

    def queued_behaviour(self):
        # do we have to wait and restart this somehow??
        try:
            status = deepcopy(self._customisation.status)
            self.transition(status)
        except CustomisationError as exc:
            self.log = exc
            self.transition("FAILED")

    def running_behaviour(self):
        time.sleep(1)
        try:
            status = deepcopy(self._customisation.status)
            self.transition(status)
        except CustomisationError as exc:
            self.log = exc
            self.transition("FAILED")

    def done_behaviour(self):
        states = tailor_download(self._customisation, self._output_dir, self._token)
        logger.info(f"States after download: {states}")
        download_success = all((x == "DOWNLOADED" for x in states.values()))
        if download_success:
            self.transition("DOWNLOADED", states)
        else:
            self.transition("DOWNLOAD_ERROR", states)

    def killed_behaviour(self):
        # TODO: check for existence of killed status in order tracking file
        self.log = deepcopy(self._customisation.logfile)
        self.delete_customisation()
        self.transition("BREAK")

    def failed_behaviour(self):
        # TODO: check for existence of failed status in order tracking file
        self.log = deepcopy(self._customisation.logfile)
        self.delete_customisation()
        self.transition("BREAK")

    def downloaded_behaviour(self):
        self.log = deepcopy(self._customisation.logfile)
        self.delete_customisation()
        self.transition("BREAK")

    def download_error_behaviour(self):
        self.log = deepcopy(self._customisation.logfile)
        self.transition("BREAK")

    def transition(self, new_state, download_states=None):
        if self._state != new_state:
            logger.info(f"{self}: State change: {self._state} -> {new_state}")
        if new_state not in self._state_transitions[self._state]:
            raise InvalidStateTransition(
                f"Tried to transition from state {self._state} to {new_state}, "
                "which is not allowed"
            )

        update_order_file(
            self._order_file,
            self._customisation._id,
            self._product._id,
            new_state,
            download_states,
        )
        if new_state == "BREAK":
            self.exit_state = self._state
        self._state = new_state

    def delete_customisation(self):
        try:
            self._customisation.delete()
        except CustomisationError:
            logger.warn(f"Failed to delete {self._customisation._id}")


class InvalidStateTransition(Exception):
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
