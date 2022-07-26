import re
import requests
from urllib.parse import urlparse

# TODO: Is this ok?
def eumdac_raise_for_status(msg, response, exc_cls):
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        url = urlparse(response.url)
        query = re.sub(r"access_token=.*&", "access_token=???&", url.query)
        exception = exc_cls(msg)
        exception.table_desc = (
            f"| {url.path} | {query} | {response.status_code} | {response.text} |"
        )
        # TODO: remove print
        print(exception.table_desc)
        raise exc_cls(msg) from exc


class EumdacError(Exception):
    pass


class DataTailorError(EumdacError):
    pass


class CustomisationError(EumdacError):
    pass


class AlreadyDeletedCustomisationError(CustomisationError):
    pass


class UnableToGetCustomisationError(CustomisationError):
    pass
