import json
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
        # TODO: verify that this is indeed valid response parsing
        try:
            tokens = list(filter(bool, re.split("[\s]*[|][\s]*", exception.table_desc)))
            desc = json.loads(tokens[-1])
            desc["status"] = int(tokens[-2])
        except:
            pass
        raise exc_cls(msg, desc) from exc


class EumdacError(Exception):
    def __init__(self, msg, desc=None):
        self.desc = desc
        super().__init__(msg)


class DataTailorError(EumdacError):
    pass


class CustomisationError(EumdacError):
    pass


class AlreadyDeletedCustomisationError(CustomisationError):
    pass


class UnableToGetCustomisationError(CustomisationError):
    pass


class FatalEumdacError(EumdacError):
    def __init__(self, eumdac_error):
        super().__init__(eumdac_error.args[0], eumdac_error.desc)


fatal_error_responses = [
    400,
]


def check_error_response_fatal(error):
    if isinstance(error, EumdacError):
        if error.desc["status"] in fatal_error_responses:
            raise FatalEumdacError(error)
    else:
        return
