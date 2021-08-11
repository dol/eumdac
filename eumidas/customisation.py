"""Module contianing the customisation class"""
import time
from datetime import datetime
from contextlib import contextmanager


class Customisation:
    update_margin = 5  # seconds
    _creation_time_format = '%Y%m%dT%H%M%SZ'

    def __init__(self, customisation_id, datatailor, properties=None):
        self._id = customisation_id
        self.datatailor = datatailor
        if properties is None:
            self._last_update = 0
            self._update_properties()
        else:
            self._properties = properties
            self._last_update = time.time()
            token = self.datatailor.token
            self._logfile = self.datatailor.endpoints.datatailor \
                                .customisations_load_logfile(token, self._id)

    def __str__(self):
        return self._id

    def __repr__(self):
        return f"{self.__class__}({self._id})"

    def _update_properties(self):
        now = time.time()
        expired = now - self._last_update > self.update_margin
        token = self.datatailor.token
        if expired:
            self._properties = self.datatailor.endpoints.datatailor \
                                   .customisations_get_state(token, self._id)
            self._logfile = self.datatailor.endpoints.datatailor \
                                .customisations_load_logfile(token, self._id)
            self._last_update = now

    @property
    def creation_time(self):
        return datetime.strptime(
            self._properties['creation_time'],
            self._creation_time_format
        )

    @property
    def backend(self):
        return self._properties['backend_id']

    @property
    def product_type(self):
        return self._properties['product_id']

    @property
    def processing_steps(self):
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
        self._update_properties()
        return self._logfile

    @contextmanager
    def stream_output(self, output):
        outputs = self.outputs
        if output not in outputs:
            raise ValueError(f"{output} not in {outputs}")
        with self.datatailor.endpoints.datatailor \
                 .download_stream(self.datatailor.token, output) as stream:
            yield stream

    def delete(self):
        token = self.datatailor.token
        self.datatailor.endpoints.datatailor.delete_customisations(token, [self._id])
