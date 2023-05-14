import json
from typing import *

import random
import requests
import time

from datetime import datetime
from typing import Any, Callable

from eumdac.logging import logger


def throttle(method: str, url: str, *args: Any, **kwargs: Any) -> requests.Response:
    """
    A decorator function that throttles HTTP requests that return a 429 response code, indicating that the request has
    exceeded the rate limit of the API. The function will automatically retry the request after a backoff period.

    Args:
        method (str): The HTTP method for the request, e.g. 'GET', 'POST', etc.
        url (str): The URL for the request.
        *args (Any): Optional positional arguments to pass to the requests method.
        **kwargs (Any): Optional keyword arguments to pass to the requests method.

    Returns:
        requests.Response: The response object from the requests library.

    Raises:
        Any exceptions raised by the requests library.

    """

    while True:
        response = getattr(requests, method.lower())(url, *args, **kwargs)
        if response.status_code == 429:
            try:
                rd = json.loads(response.text)
                message = rd["message"]["reason"]

                if message == "Maximum number of requests exceeded":
                    # request limits in all user tiers higher than 1/s
                    logger.warning(f"{message}: throttling for 1s")
                    time.sleep(1)

                if message == "Traffic limits exceeded":
                    timestamp = int(rd["message"]["retryAfter"]) / 1000
                    utc_endtime = datetime.utcfromtimestamp(timestamp)
                    duration = utc_endtime - datetime.utcnow()
                    if duration.total_seconds() > 0:
                        logger.warning(f"{message}: operation will resume in {duration}")
                        time.sleep(duration.total_seconds())

                if message == "Maximum number of connections exceeded":
                    # too many parallel requests
                    backoff = random.randint(1, 6) * 10
                    logger.warning(f"{message}: throttling for {backoff}s")
                    time.sleep(5)

            except (ValueError, KeyError, TypeError):
                logger.error(f"Received unexpected response: {response}")
                return response

        else:
            return response
