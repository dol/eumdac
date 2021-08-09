"""Module containing the Data Store Product class."""
from datetime import datetime
from contextlib import contextmanager


class Product:
    """Product of a Collection in the Data Store

    Attributes:
        datastore: Reference to the Data Store
        download_url: URL to the download endpoint of the Data Store

    Arguments:
        product_id: Data Store ID of the product
        datastore: Reference to the Data Store
    """

    def __init__(self, prdouct_id, datastore):
        self._id = prdouct_id
        self.datastore = datastore

        # properties to load on demand
        self._properties = None

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    def _ensure_properties(self):
        if self._properties is not None:
            return
        # browse response contains the sip entries
        collection_id, b_geometry, b_properties = self.datastore.endpoints.datastore \
                                                      .browse_product_details(self._id)
        # metadata contains more detailed information
        collection_id, geometry, properties = self.datastore.endpoints.datastore \
                                                  .download_product_metadata(self._id)
        self._collection = self.datastore.get_collection(collection_id)
        self._geometry = {**b_geometry, **geometry}
        self._properties = {**b_properties, **properties}

    @property
    def collection(self):
        """Reference to the Collection"""
        self._ensure_properties()
        return self._collection

    @property
    def sensing_start(self):
        """Sensing start date"""
        self._ensure_properties()
        sensing_start, sensing_end = self._properties['date'].split('/')
        return datetime.fromisoformat(sensing_start[:26])

    @property
    def sensing_end(self):
        """Sensing end date"""
        self._ensure_properties()
        sensing_start, sensing_end = self._properties['date'].split('/')
        return datetime.fromisoformat(sensing_end[:26])

    @property
    def satellite(self):
        """Platform or Mission related to the product"""
        self._ensure_properties()
        satellites = [
            acquisition['platform']['platformShortName']
            for acquisition in self._properties['acquisitionInformation']
        ]
        return ', '.join(satellites)

    @property
    def instrument(self):
        """Instrument related to the product"""
        self._ensure_properties()
        instruments = [
            acquisition['instrument']['instrumentShortName']
            for acquisition in self._properties['acquisitionInformation']
        ]
        return ', '.join(instruments)

    @property
    def size(self):
        """Size of the product"""
        self._ensure_properties()
        return self._properties['productInformation']['size']

    @property
    def identifier(self):
        """Data Store ID of the product"""
        return self._id

    @property
    def entries(self):
        """Files inside the product"""
        self._ensure_properties()
        return tuple(self._properties['entries'])

    @contextmanager
    def open(self, entry=None):
        """Opens a stream to download the product content.

        Note:
            A Data Store product refers to a zip archive containing the data.

        Arguments:
            entry (optional): specific file inside the product
        """
        token = self.datastore.token
        with self.datastore.endpoints.datastore \
                 .download_stream(self._id, token, entry=entry) as stream:
            yield stream
