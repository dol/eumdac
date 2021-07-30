"""Module containing the Data Store Collection class."""
import re


class Collection:
    """Collection in the Data Store

    Attributes:
        datastore: Reference to the Data Store

    Arguments:
        collection_id: Data Store ID of the collection
        datastore: Reference to the Data Store
    """
    # Title and abstract come with squences of whitespace in the text.
    # We use this regex to substitue them with a normal space.
    _whitespaces = re.compile(r'\s+')

    def __init__(self, collection_id, datastore):
        self._id = collection_id
        self.datastore = datastore

        # properties to load on demand
        self._geometry = None
        self._properties = None

    def _ensure_properties(self):
        if self._properties is not None:
            return
        geometry, properties = self.datastore.endpoints.datastore \
                                   .browse_collection_details(self._id)
        self._geometry = geometry
        self._properties = properties
        self._properties['title'] = self._whitespaces.sub(' ', properties['title'])
        self._properties['abstract'] = self._whitespaces.sub(' ', properties['abstract'])

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    @property
    def abstract(self):
        """Detailed description of the collection products"""
        self._ensure_properties()
        return self._properties['abstract']

    @property
    def title(self):
        """Collection title"""
        self._ensure_properties()
        return self._properties['title']

    @property
    def identifier(self):
        """Data Store ID of the collection"""
        return self._id

    def search(self, start=None, end=None, bbox=None, geometry=None,
               satellite=None, timeliness=None, sort=None,
               geo_uid=None, limit=100):
        """Product search inside the collection

        Arguments:
            start (optional): after start date
            end (optional): before end date
            bbox (optional): intersecting bounding box
            geometry (optional): with geometry
            satellite (optional): of platform or mission
            timeliness (optional): of a given timeliness
            sort (optional): sort results by
            geo_uid (optional): ?
            limit (optional): limit results
        """
        query = dict(
            start=start, end=end, bbox=bbox, geometry=geometry,
            satellite=satellite, timeliness=timeliness, sort=sort,
            geo_uid=geo_uid, limit=limit
        )
        product_ids = self.datastore.endpoints.datastore \
                          .search_products(self._id, **query)
        products = [
            self.datastore.get_product(product_id)
            for product_id in product_ids
        ]
        return products
