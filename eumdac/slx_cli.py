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

from datetime import datetime
from dateutil.parser import parse
from pathlib import Path

from docopt import docopt

import eumdac
from eumdac.collection import Collection
from eumdac.product import Product
from eumdac.cli import load_credentials


def main():
    args = docopt(__doc__)
    collection_id = args["--collection"]
    product_id = args["--product"]
    output_dir = Path(args["--output_dir"])
    start = args["<start>"]
    stop = args["<stop>"]

    token = eumdac.AccessToken(load_credentials(None))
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
        products = [product_id]

    products = [datastore.get_product(collection_id, p_id) for p_id in products]

    print(args)
    output_dir.mkdir(exist_ok=True)
    download(datastore, products, output_dir)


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
