"""This module contains the endpoints services classes

The Endpoints object is an interface for the actual data
services. Http(s) requests should only be made in this module.
"""

import re
import os
import json
import time
import urllib.parse
from configparser import ConfigParser
from pkg_resources import resource_filename
from contextlib import contextmanager

import requests


class HTTPBearerAuth(requests.auth.AuthBase):
    """Attaches HTTP Bearer Authentication to the given Request object.

    Attributes:
        token: Bearer token

    Arguments:
        token: Bearer token
    """
    def __init__(self, token):
        self.token = token

    def __call__(self, request):
        request.headers["authorization"] = f"Bearer {self.token}"
        return request


class Endpoints:
    """Exposes all Data Services endpoints"""
    def __init__(self, inifile=None):
        self.urls = ConfigParser()
        self.urls.read(inifile or resource_filename('eumidas', 'endpoints.ini'))
        self.token = TokenEndpoints(self.urls)
        self.datastore = DataStoreEndpoints(self.urls)
        self.datatailor = DataTailorEndpoints(self.urls)

    def __eq__(self, other):
        return self.urls == other.urls


class TokenEndpoints:
    """Implements the token endpoint functions"""
    def __init__(self, urls):
        self.urls = urls

    def request_token(self, credentials):
        consumer_key, consumer_secret = credentials
        auth = requests.auth.HTTPBasicAuth(
            consumer_key,
            consumer_secret
        )
        now = time.time()
        response = requests.post(
            self.urls.get('token', 'token'),
            auth=auth,
            data={'grant_type': 'client_credentials'}
        )
        token_data = response.json()
        expiration = now + token_data["expires_in"]
        access_token = token_data["access_token"]
        return access_token, expiration


class DataStoreEndpoints:
    """Implements the data store endpoint functions"""
    _search_results_per_page = 100
    _extract_filename = re.compile(r'filename="(.*?)"')

    def __init__(self, urls):
        self.urls = urls

    def browse_list_collections(self):
        browse_url = self.urls.get('datastore', 'browse')
        url = f"{browse_url}/collections"
        response = requests.get(url, params={'format': 'json'})
        response.raise_for_status()
        collection_ids = [
            item['title'] for item in response.json()['links']
        ]
        return collection_ids

    def browse_collection_details(self, collection_id):
        url = '/'.join([
            self.urls.get('datastore', 'browse'),
            'collections',
            urllib.parse.quote(collection_id)
        ])
        response = requests.get(url, params={'format': 'json'})
        response.raise_for_status()
        geometry = response.json()['collection']['geometry']
        properties = response.json()['collection']['properties']
        properties.pop("links")
        return geometry, properties

    def browse_product_details(self, product_id):
        url = '/'.join([
            self.urls.get('datastore', 'browse'),
            'products',
            urllib.parse.quote(product_id)
        ])
        response = requests.get(url, params={'format': 'json'})
        response.raise_for_status()
        geometry = response.json()['geometry']
        properties = response.json()['properties']
        collection_id = properties.pop('parentIdentifier')
        links = properties.pop('links')
        properties['entries'] = [
            item['title'] for item in links['sip-entries']
        ]
        return collection_id, geometry, properties

    def search_products(self, collection_id, start=None, end=None, bbox=None,
                        geometry=None, satellite=None, timeliness=None, sort=None,
                        geo_uid=None, limit=100):
        if hasattr(start, 'isoformat'):
            start = start.isoformat()
        if hasattr(end, 'isoformat'):
            end = end.isoformat()
        results_per_page = min(self._search_results_per_page, limit)
        _params = {
            'format': 'json',
            'pi': collection_id,
            'c': results_per_page,
            'dtstart': start,
            'dtend': end,
            'bbox': bbox,
            'geo': geometry,
            'sat': satellite,
            'timeliness': timeliness,
            'sort': sort,
            'id': geo_uid,
        }
        # drop None values
        params = {
            key: value for key, value in _params.items()
            if value is not None
        }
        url = self.urls.get('datastore', 'search')
        product_ids = []
        start_index = 0
        with requests.Session() as session:
            while len(product_ids) < limit:
                params['si'] = start_index
                response = session.get(url, params=params)
                response.raise_for_status()
                content = response.json()
                total_results = content['properties']['totalResults']
                page_results = [
                    feature['id'] for feature in content['features']
                ]
                product_ids.extend(page_results)
                if len(product_ids) >= total_results:
                    break
                if not page_results:
                    raise RuntimeError(
                        "No further search results recieved! "
                        f"expected={total_results},"
                        f"received={len(product_ids)}"
                    )
                start_index += results_per_page
        return product_ids[:limit]

    def download_product_metadata(self, produt_id):
        url = '/'.join([
            self.urls.get('datastore', 'download'),
            'products',
            urllib.parse.quote(produt_id),
            'metadata'
        ])
        response = requests.get(url, params={'format': 'json'})
        response.raise_for_status()
        geometry = response.json()['geometry']
        properties = response.json()['properties']
        collection_id = properties.pop('parentIdentifier')
        properties.pop('links')
        return collection_id, geometry, properties

    @contextmanager
    def download_stream(self, product_id, token, entry=None):
        url = '/'.join([
            self.urls.get('datastore', 'download'),
            'products',
            urllib.parse.quote(product_id)
        ])
        params = None
        if entry is not None:
            url += "/entry"
            params = {"name": entry}
        auth = HTTPBearerAuth(token)
        with requests.get(url, auth=auth, params=params,
                          stream=True) as response:
            response.raise_for_status()
            filename = self._extract_filename.search(
                response.headers["Content-Disposition"]
            ).group(1)
            response.raw.name = filename
            response.raw.decode_content = True
            yield response.raw


class DataTailorEndpoints:
    """Implements the data tailor endpoint functions"""
    def __init__(self, urls):
        self.urls = urls

    def customisations_list_all(self, token):
        """returns the list of customisation ids"""
        url = self.urls.get('tailor', 'customisations')
        auth = HTTPBearerAuth(token)
        response = requests.get(url, auth=auth)
        response.raise_for_status()
        customisation_ids = response.json()['data']
        return customisation_ids

    def customisations_create_new(self, token, product_ids, chain_config=None, chain_name=None):
        """create new customisation(s) and return list of customisation_id(s)"""
        url = self.urls.get('tailor', 'customisations')
        product_paths = '|||'.join(
            f"{self.urls.get('datastore', 'download')}/products/{product_id}"
            for product_id in product_ids
        )
        auth = HTTPBearerAuth(token)
        params = {
            "product_paths": product_paths,
            "access_token": token
        }
        if chain_config is not None:
            params['chain_config'] = json.dumps(chain_config)
        if chain_name is not None:
            params['chain_name'] = chain_name
        response = requests.post(
            url,
            auth=auth,
            params=params
        )
        response.raise_for_status()
        return response.json()['data']

    def customisations_get_state(self, token, customisation_id):
        url = f"{self.urls.get('tailor', 'customisations')}/{customisation_id}"
        auth = HTTPBearerAuth(token)
        response = requests.get(url, auth=auth)
        response.raise_for_status()
        return response.json()[customisation_id]

    def customisations_load_logfile(self, token, customisation_id):
        url = f"{self.urls.get('tailor', 'customisations')}/{customisation_id}/log"
        auth = HTTPBearerAuth(token)
        response = requests.get(url, auth=auth)
        response.raise_for_status()
        return response.json()['log_content']

    @contextmanager
    def download_stream(self, token, path):
        url = self.urls.get('tailor', 'download')
        auth = HTTPBearerAuth(token)
        params = {'path': path}
        with requests.get(url, auth=auth, params=params, stream=True) as response:
            response.raise_for_status()
            filename = os.path.basename(path)
            response.raw.name = filename
            response.raw.decode_content = True
            yield response.raw

    def delete_customisations(self, token, customisation_ids):
        url = self.urls.get('tailor', 'delete')
        payload = {"uuids": customisation_ids}
        auth = HTTPBearerAuth(token)
        response = requests.patch(url, auth=auth, json=payload)
        response.raise_for_status()
        return response.json()['message']
