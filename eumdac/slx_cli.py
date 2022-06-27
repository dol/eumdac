"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | (-p <product_id>)...) --output_dir=<out_dir> [--chain=<chain>]
    slx_dt --resume <resume_file> --output_dir=<out_dir>

Options:
  -h --help     Show this screen.
  --version     Show version.
  -c <collection_id> --collection=<collection_id>
  -p <product_id> --product=<product_id>
  --chain=<chain>
  -o <out_dir> --output_dir=<out_dir>
  -r <order_file> --resume=<order_file>
"""
import fcntl
import logging
import threading
import os
import random
import requests
import shutil
import sys
import time
import yaml

from copy import deepcopy
from contextlib import contextmanager
from collections import defaultdict
from datetime import datetime
from dateutil.parser import parse
from docopt import docopt
from pathlib import Path

import eumdac
from eumdac.cli import load_credentials
from eumdac.collection import Collection
from eumdac.product import Product
from eumdac.tailor_models import Chain
from eumdac.errors import EumdacError, DataTailorError, CustomisationError


def main():
    args = docopt(__doc__)
    order_file = args["--resume"]
    output_dir = Path(args["--output_dir"])
    output_dir.mkdir(exist_ok=True)
    token = eumdac.AccessToken(load_credentials(None))

    if order_file:
        resume(Path(order_file), token, output_dir)
        sys.exit(0)

    collection_id = args["--collection"]
    product_ids = args["--product"]
    start = args["<start>"]
    stop = args["<stop>"]
    chain = Path(args["--chain"])

    datastore = eumdac.DataStore(token)
    collection = datastore.get_collection(collection_id)

    if all((start, stop)):
        try:
            # TODO: currently using parse it can parse a lot of formats
            start = parse(start)
            stop = parse(stop)
            products = collection.search(dtstart=start, dtend=stop)
        except TypeError:
            logging.error("Please provide valid start and stop time")
            sys.exit(1)
    else:
        products = [datastore.get_product(collection_id, p_id) for p_id in product_ids]

    if chain:
        with chain.open("r", encoding="utf8") as file:
            chain = yaml.safe_load(file)
        chain = Chain(**chain)
        process_customizations(chain, products, token, output_dir)
    else:
        # plain download
        output_dir.mkdir(exist_ok=True)
        download(datastore, products, output_dir)


def process_customizations(chain, products, token, output_dir):
    datatailor = eumdac.DataTailor(token)
    products_new = list(products)
    products_handled = []
    managed_customisations = []
    remaining_retries = 5

    order_file = Path(f"order_{datetime.now().isoformat(timespec='seconds')}.yml")
    order_file = output_dir / order_file
    initialize_order_file(order_file, chain, products)

    print(f"Processing {len(products_new)} products")

    # start all customisations
    while len(products_new) > 0 and remaining_retries > 0:
        products_new = [x for x in products_new if x not in products_handled]
        if len(products_new) > 0:
            current_product = products_new[0]
            try:
                customisation = datatailor.new_customisation(current_product, chain)
                products_handled.append(current_product)
                managed_customisation = ManagedCustomisation(
                    customisation, output_dir, token, current_product, order_file
                )
                managed_customisations.append(managed_customisation)
                managed_customisation.start()
                print(
                    f"Started customisation {customisation} "
                    f"({len(managed_customisations)} / {len(products)})"
                )
            except EumdacError as exc:
                # if we already started customisations, wait for a random one
                if len(managed_customisations) > 0:
                    random.choice(managed_customisations).join()
                else:
                    remaining_retries -= 1
                    if remaining_retries < 1:
                        print("Error retry limit reached")
                    time.sleep(5)
    # wait for all customisations to finish
    for managed_customisation in managed_customisations:
        managed_customisation.join()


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


def update_order_file(order_file, customisation_id, product_id, status):
    with open_locked(order_file, "r+") as orf:
        order = yaml.safe_load(orf)
        order["products_to_process"][product_id]["state"] = status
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


def resume(order_file, token, output_dir):
    with order_file.open("r") as orf:
        order = yaml.safe_load(orf)
    datastore = eumdac.DataStore(token)
    chain = Chain(**order["chain"])
    datatailor = eumdac.DataTailor(token)
    products = []
    for p_id, p_info in order["products_to_process"].items():
        if p_info["state"] == "DOWNLOADED":
            try:
                cust = datatailor.get_customisation(p_info["customisation"])
                cust.delete()
            except CustomisationError:
                pass
            continue
        if p_info["state"] in ["DONE", "QUEUED", "RUNNING"]:
            try:
                print(f"Try to download {p_info['customisation']}")
                states = tailor_download(cust, output_dir, token)
                if not all((x == "DOWNLOADED" for x in states)):
                    print("Not all products were downloaded successfully")
                    products.append(datastore.get_product(p_info["col_id"], p_id))
            except EumdacError:
                print("Not all products were downloaded successfully")
                products.append(datastore.get_product(p_info["col_id"], p_id))
            continue
        products.append(datastore.get_product(p_info["col_id"], p_id))
    process_customizations(chain, products, token, output_dir)


def tailor_download(customisation, output_dir, token) -> None:
    results = customisation.outputs
    # Create output path if it does not exist
    print(f"Output directory: {os.path.abspath(output_dir)}")

    # Download all the output files into the output path
    states = ["NOPE"] * len(results)
    for idx, result in enumerate(results):
        print("Downloading " + os.path.basename(result))
        url = "https://api.eumetsat.int/epcs/download?path=" + result
        response = requests.get(url, headers={"Authorization": f"Bearer {token}"})
        output = output_dir
        if response.status_code == 200:
            product_path = os.path.join(output, os.path.basename(result))
            with open(product_path, "wb") as prod_obj:
                prod_obj.write(response.content)
            print(f"{os.path.basename(result)} has been downloaded.")
            states[idx] = "DOWNLOADED"
        else:
            print(f"{os.path.basename(result)} couldn't be downloaded: {response}")
    return states


class ManagedCustomisation(threading.Thread):
    def __init__(self, customisation, output_dir, token, product, order_file):
        self._customisation = customisation
        self._token = token
        self._output_dir = output_dir
        self._product = product
        self._order_file = order_file
        self.result = 'IN_PROGRESS'
        self.log = ""
        super().__init__()

    def tailor_download(self) -> None:
        states = tailor_download(self._customisation, self._output_dir, self._token)
        update_order_file(
            self._order_file,
            self._customisation._id,
            self._product._id,
            "DOWNLOADED"
            if all((x == "DOWNLOADED" for x in states))
            else "DOWNLOAD ERROR",
        )

    def run(self):
        while True:
            try:
                status = deepcopy(self._customisation.status)
                update_order_file(
                    self._order_file, self._customisation._id, self._product._id, status
                )
                if status in ["FAILED", "KILLED", "DONE"]:
                    # customisation is finished, results can be retrieved
                    if status == "DONE":
                        self.tailor_download()

                    self.result = status
                    self.log = deepcopy(self._customisation.logfile)
                    self._customisation.delete()
                    break
                time.sleep(1)
            except EumdacError as exc:
                self.result = "FAILED"
                self.log = exc
                return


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


if __name__ == '__main__':
    main()
