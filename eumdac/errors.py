"""
This module defines errors and error handling functions for eumdac.
"""
import json
import re
from typing import *
from urllib.parse import urlparse

import requests


def eumdac_raise_for_status(
    msg: str, response: requests.Response, exc_cls: Type[Exception]
) -> None:
    """take a message and a requests response to transform it into a eumdac error."""
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        url = urlparse(response.url)
        extra_info = json.loads(response.text)
        extra_info.update({"url": url, "status": response.status_code})
        exception = exc_cls(msg, extra_info)
        raise exception from exc


class EumdacError(Exception):
    """All eumdac errors will inherit from a EumdacError"""

    def __init__(self, msg: str, extra_info: Optional[Dict[str, Any]] = None):
        self.extra_info = extra_info
        super().__init__(msg)


class GracefulAbortError(EumdacError):
    """Error related to abort conditions when creating customisations"""


class DataTailorError(EumdacError):
    """Errors related to DataTailor operations"""


class ProductError(EumdacError):
    """Errors related to products"""


class CustomisationError(EumdacError):
    """Errors related to customisations"""


class AlreadyDeletedCustomisationError(CustomisationError):
    """Error for delete on customisations that are already deleted"""


class UnableToGetCustomisationError(CustomisationError):
    """Error when retrieval of customisation fails"""


class FatalEumdacError(EumdacError):
    """Unrecoverable Error"""

    def __init__(self, eumdac_error: EumdacError):
        super().__init__(eumdac_error.args[0], eumdac_error.extra_info)


class ExceedingNumberOfCustomisationsEumdacError(EumdacError):
    """Error for server responding that maximum number of customisations is reached"""

    def __init__(self, eumdac_error: EumdacError, number_of_customisations: int):
        super().__init__(eumdac_error.args[0], eumdac_error.extra_info)
        self.number_of_customisations = number_of_customisations


fatal_error_responses = {
    400: [""],
}

number_of_customisation_responses = {
    500: ["You are exceeding your maximum number"],
}


def check_error_response(error: Exception) -> None:
    """helper function to check error responses from the server"""
    if isinstance(error, EumdacError):
        if error.extra_info and error.extra_info["status"] in fatal_error_responses:
            if any(
                fatal_response in error.extra_info["description"]
                for fatal_response in fatal_error_responses[error.extra_info["status"]]
            ):
                raise FatalEumdacError(error)

        if error.extra_info and error.extra_info["status"] in number_of_customisation_responses:
            if any(
                number_response in error.extra_info["description"]
                for number_response in number_of_customisation_responses[error.extra_info["status"]]
            ):
                response_match = re.search(r"([\d]+)", error.extra_info["description"])
                if response_match:
                    number = int(response_match[0])
                else:
                    number = -1
                raise ExceedingNumberOfCustomisationsEumdacError(error, number)

    else:
        return
