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
        desc = json.loads(response.text)
        desc["status"] = response.status_code
        exception = exc_cls(msg, desc)
        exception.table_desc = (
            f"| {url.path} | {query} | {response.status_code} | {response.text} |"
        )
        raise exception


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


fatal_error_responses = {
    400: [""],
}


def check_error_response_fatal(error):
    if isinstance(error, EumdacError):
        if error.desc and error.desc["status"] in fatal_error_responses:
            if any(
                fatal_response in error.desc["description"]
                for fatal_response in fatal_error_responses[error.desc["status"]]
            ):
                raise FatalEumdacError(error)
    else:
        return
