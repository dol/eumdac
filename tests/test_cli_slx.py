import datetime

import eumdac
from eumdac.collection import Collection
from eumdac.product import Product
from eumdac.cli import load_credentials

def test_download_queueing():
    token = eumdac.AccessToken(load_credentials(None))
    datastore = eumdac.DataStore(token)
    collection_id = 'EO:EUM:DAT:MSG:MSG15-RSS'
    end = datetime.datetime.now()
    start = end - datetime.timedelta(hours=24)
    collection = datastore.get_collection(collection_id)
    products = collection.search(dtstart=start, dtend=end)

    for product_id in products:
        product = datastore.get_product(collection_id, product_id)

        for entry in product.entries:
            with product.open(entry=entry) as fsrc:
                output = fsrc.name
                if output.is_file():
                    continue

                print(f"Downloading {fsrc.name}")

if __name__ == "__main__":
    test_download_queueing()
