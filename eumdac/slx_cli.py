"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | -p <product_id>) --output_dir=<out_dir>   [--area-of-interest=<aoi>] [--chain=<chain>]

Options:
  -h --help     Show this screen.
  --version     Show version.
  -c <collection_id> --collection=<collection_id>
  -p <product_id> --product=<product_id>
  --area_of_interest=<aoi>
  --chain=<chain>
  -o <out_dir> --output_dir=<out_dir>
"""
import shutil
import sys
import logging
import multiprocessing
import random
import time
import yaml

from copy import deepcopy
from datetime import datetime
from dateutil.parser import parse
from pathlib import Path

from docopt import docopt

import eumdac
from eumdac.collection import Collection
from eumdac.product import Product
from eumdac.cli import load_credentials
from eumdac.tailor_models import Chain


def main():
    args = docopt(__doc__)
    collection_id = args["--collection"]
    product_id = args["--product"]
    output_dir = Path(args["--output_dir"])
    start = args["<start>"]
    stop = args["<stop>"]
    chain = args["--chain"]

    token = eumdac.AccessToken(load_credentials(None))
    datastore = eumdac.DataStore(token)
    datatailor = eumdac.DataTailor(token)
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
        products = [product_id]

    products = [datastore.get_product(collection_id, p_id) for p_id in products]

    if chain:
        # we need to create and manage datatailor jobs
        with open(chain, "r") as file:
            chain = yaml.safe_load(file)
        chain = Chain(**chain)

        products_new = products[:]
        products_handled = []
        managed_customisations = []
        remaining_retries = 5

        print(f"Downloading {len(products_new)} products")

        # start all customisations
        while len(products_new) > 0 and remaining_retries > 0:
            products_new = [x for x in products_new if x not in products_handled]
            if len(products_new) > 0:
                current_product = products_new[0]
                try:
                    customisation = datatailor.new_customisation(current_product, chain)
                    products_handled.append(current_product)
                    managed_customisation = ManagedCustomisation(
                        customisation, output_dir, token
                    )
                    managed_customisations.append(managed_customisation)
                    managed_customisation.start()
                except Exception as e:
                    print(f'Could not process product {current_product}: {e}')
                    # if we already started customisations, wait for a random one
                    if len(managed_customisations) > 0:
                        random.choice(managed_customisations).join()
                    else:
                        remaining_retries -= 1
                        time.sleep(5)
        # wait for all customisations to finish
        for managed_customisation in managed_customisations:
            managed_customisation.join()

    else:
        # plain download
        output_dir.mkdir(exist_ok=True)
        download(datastore, products, output_dir)


class ManagedCustomisation(multiprocessing.Process):
    def __init__(self, customisation, output_dir, token):
        self._customisation = customisation
        self._token = token
        self._output_dir = output_dir
        self.result = 'IN_PROGRESS'
        self.log = ""
        super().__init__()

    def tailor_download(self, customisation, output_dir, token) -> None:
        import requests
        import os

        results = customisation.outputs
        # Create output path if it does not exist
        print(f"Output directory: {os.path.abspath(output_dir)}")
        if not os.path.exists(output_dir):
            print(f"Output directory {output_dir} does not exist. It will be created.")
            os.makedirs(output_dir)

        # Download all the output files into the output path
        print(f"Downloading {len(results)} output results")
        for result in results:
            print("Downloading " + os.path.basename(result))
            url = "https://api.eumetsat.int/epcs/download?path=" + result
            response = requests.get(
                url, headers={"Authorization": "Bearer {}".format(token)}
            )
            output = output_dir
            if response.status_code == 200:
                product_path = os.path.join(output, os.path.basename(result))
                open(product_path, "wb").write(response.content)
                print(f"{os.path.basename(result)} has been downloaded.")
            else:
                print(f"{os.path.basename(result)} couldn't be downloaded: {response}")

    def run(self):
        while True:
            try:
                status = deepcopy(self._customisation.status)
                if status in ["FAILED", "KILLED", "DONE"]:
                    # customisation is finished, results can be retrieved
                    if status == "DONE":
                        self.tailor_download(
                            self._customisation, self._output_dir, self._token
                        )

                    self.result = status
                    self.log = deepcopy(self._customisation.logfile)
                    self._customisation.delete()
                    break
                else:
                    time.sleep(1)
            except Exception as e:
                self.result = "FAILED"
                self.log = e
                return


def next_n(iterable, n):
    ret = []
    for i in iterable:
        ret.append(i)
        if len(ret) == n:
            yield ret
            ret = []
    if ret:
        yield ret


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
