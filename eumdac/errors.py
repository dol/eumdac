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
        extra_info = json.loads(response.text)
        extra_info.update({"status": response.status_code})
        exception = exc_cls(msg, extra_info)
        raise exception


class EumdacError(Exception):
    def __init__(self, msg, extra_info=None):
        self.extra_info = extra_info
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
        super().__init__(eumdac_error.args[0], eumdac_error.extra_info)


class ExceedingNumberOfCustomisationsEumdacError(EumdacError):
    def __init__(self, eumdac_error, number_of_customisations):
        super().__init__(eumdac_error.args[0], eumdac_error.extra_info)
        self.number_of_customisations = number_of_customisations


fatal_error_responses = {
    400: [""],
}

number_of_customisation_responses = {
    500: ["You are exceeding your maximum number"],
}


def check_error_response(error):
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
                number = int(re.search(r"([\d]+)", error.extra_info["description"])[0])
                raise ExceedingNumberOfCustomisationsEumdacError(error, number)

    else:
        return
