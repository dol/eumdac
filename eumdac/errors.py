import requests

# TODO: Is this ok?
def eumdac_raise_for_status(msg, response, exc_cls):
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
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
