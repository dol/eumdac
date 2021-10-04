"""Module contianing the customisation class"""
import time
from datetime import datetime
from contextlib import contextmanager

import requests


class Customisation:
    update_margin = 0.5  # seconds
    _creation_time_format = '%Y%m%dT%H%M%SZ'

    def __init__(self, customisation_id, datatailor):
        self._id = customisation_id
        self.datatailor = datatailor
        self._deleted = False
        # lazy load properties
        self._last_update = 0
        self._properties = {}

    @classmethod
    def from_properties(cls, properties, datatailor):
        _properties = properties.copy()
        instance = cls(_properties.pop("id"), datatailor)
        instance._last_update = time.time()
        instance._properties = _properties
        return instance

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, exc_traceback):
        self.delete()

    def _load_logfile(self):
        if self._deleted:
            raise RuntimeError("Customisation already deleted.")
        url = self.datatailor.urls.get(
            'tailor', 'customisation log',
            vars={'customisation_id': self._id}
        )
        response = requests.get(url, auth=self.datatailor.token.auth)
        response.raise_for_status()
        return response.json()['log_content']

    def _update_properties(self):
        if self._deleted:
            raise RuntimeError("Customisation already deleted.")
        now = time.time()
        expired = now - self._last_update > self.update_margin
        if expired:
            url = self.datatailor.urls.get(
                'tailor', 'customisation',
                vars={'customisation_id': self._id}
            )
            response = requests.get(url, auth=self.datatailor.token.auth)
            response.raise_for_status()
            self._properties = response.json()[self._id]
            self._last_update = now

    @property
    def creation_time(self):
        self._update_properties()
        return datetime.strptime(
            self._properties['creation_time'],
            self._creation_time_format
        )

    @property
    def backend(self):
        self._update_properties()
        return self._properties['backend_id']

    @property
    def product_type(self):
        self._update_properties()
        return self._properties['product_id']

    @property
    def processing_steps(self):
        self._update_properties()
        return self._properties['required_processing_steps']

    @property
    def status(self):
        self._update_properties()
        return self._properties['status']

    @property
    def progress(self):
        self._update_properties()
        return self._properties['progress']

    @property
    def duration(self):
        self._update_properties()
        return self._properties['processing_duration']

    @property
    def outputs(self):
        self._update_properties()
        return self._properties['output_products']

    @property
    def logfile(self):
        return self._load_logfile()

    @contextmanager
    def stream_output(self, output):
        if self._deleted:
            raise RuntimeError("Customisation already deleted.")
        if output not in self.outputs:
            raise ValueError(f"{output} not in {self.outputs}")
        url = self.datatailor.urls.get('tailor', 'download')
        auth = self.datatailor.token.auth
        params = {'path': output}
        with requests.get(url, auth=auth, params=params, stream=True) as response:
            response.raise_for_status()
            response.raw.name = output.split('/')[-1]
            response.raw.decode_content = True
            yield response.raw

    def delete(self):
        if not self._deleted:
            url = self.datatailor.urls.get('tailor', 'delete')
            payload = {"uuids": [self._id]}
            auth = self.datatailor.token.auth
            response = requests.patch(url, auth=auth, json=payload)
            response.raise_for_status()
            self._deleted = True
