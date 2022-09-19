"""EUMETSAT Data Access Client"""
from __future__ import annotations
from .__version__ import __title__, __documentation__, __version__  # noqa

import argparse
import itertools
import os
import pathlib
import re
import shlex
import signal
import stat
import sys

from datetime import datetime
from typing import TYPE_CHECKING

import requests
import yaml

from requests.exceptions import HTTPError
import time
import json

import eumdac

from eumdac.config import get_config_dir, get_credentials_path, load_credentials
from eumdac.logging import logger, init_logger
from eumdac.slx_cli import SlxDtApp, AngrySigIntHandler
from eumdac.fake import FakeDataStore, FakeDataTailor  # type: ignore

if TYPE_CHECKING:  # pragma: no cover
    from typing import Optional, Any, Union, Dict
    from eumdac.product import Product

    if sys.version_info < (3, 9):
        from typing import Sequence, Iterable
    else:
        from collections.abc import Sequence, Iterable


class SetCredentials(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Union[str, Sequence[Any], None],
        option_string: Optional[str] = None,
    ) -> None:
        token = eumdac.AccessToken(values)  # type: ignore[arg-type]
        config_dir = get_config_dir()
        config_dir.mkdir(exist_ok=True)
        credentials_path = get_credentials_path()
        credentials_path.touch(mode=(stat.S_IRUSR | stat.S_IWUSR))

        try:
            logger.info(f"Credentials are correct. Token was generated: {token}")
            try:
                with credentials_path.open(mode="w") as file:
                    file.write(",".join(values))  # type: ignore[arg-type]
                namespace.credentials = values
                logger.info(f"Credentials are written to file {credentials_path}")
            except OSError:
                logger.error(
                    "Credentials could not be written to {credentials_path}. Please review your configuration."
                )
        except HTTPError as e:
            if e.response.status_code == 401:
                logger.error(
                    "The provided credentials are not valid. "
                    "Get your personal credentials at https://api.eumetsat.int/api-key",
                )
            else:
                report_request_error(e.response)

        parser.exit()


class CommandAction(argparse._SubParsersAction):  # type: ignore[type-arg]
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Union[str, Sequence[Any], None],
        option_string: Optional[str] = None,
    ) -> None:
        super().__call__(parser, namespace, values, option_string=option_string)
        requires_credentials = [
            command
            for command, parser in self._name_parser_map.items()
            if any(action.dest == "credentials" for action in parser._actions)
        ]
        if namespace.command in requires_credentials and namespace.credentials is None:
            namespace.credentials = load_credentials(parser)


def describe(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    if args.collection is None and args.product is None:
        for collection in datastore.collections:
            logger.info(f"{collection} - {collection.title}")
    elif args.collection is not None and args.product is None:
        collection = datastore.get_collection(args.collection)
        date = collection.metadata["properties"].get("date", "/")
        match = re.match(r"([^/]*)/([^/]*)", date)
        start_date, end_date = match.groups()  # type: ignore[union-attr]
        start_date = start_date or "-"
        end_date = end_date or "now"
        logger.info(f"{collection} - {collection.title}")
        logger.info(f"Date: {start_date} - {end_date}")
        logger.info(collection.abstract)
        logger.info(f'Licence: {"; ".join(collection.metadata["properties"].get("rights", "-"))}')
    elif args.collection is None and args.product is not None:
        raise ValueError("Product ID requires a Collection ID!")
    else:
        product = datastore.get_product(args.collection, args.product)
        attributes = {
            "Mission": product.satellite,
            "Instrument": product.instrument,
            "Sensing Start": "none"
            if (product.sensing_start is False)
            else f"{product.sensing_start.isoformat(timespec='milliseconds')}Z",
            "Sensing End": "none"
            if (product.sensing_end is False)
            else f"{product.sensing_end.isoformat(timespec='milliseconds')}Z",
            "Size": f"{product.size} KB",
        }
        lines = [f"{product.collection} - {product}"] + [
            f"{key}: {value}" for key, value in attributes.items()
        ]
        logger.info("\n".join(lines))


def search(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    for collection in args.collection:
        collection = datastore.get_collection(collection)
        if (
            (args.time_range and args.dtstart)
            or (args.time_range and args.dtend)
            or (args.time_range and args.dtstart and args.dtend)
        ):
            raise ValueError("You can't combine --time-range and --start/--end.")
        elif (args.time_range and not args.dtstart) and (args.time_range and not args.dtend):
            start, end = args.time_range
            _query = {
                "dtstart": start,
                "dtend": end,
                "bbox": args.bbox,
                "geo": args.geo,
                "sat": args.sat,
                "sort": args.sort,
                "cycle": args.cycle,
                "orbit": args.orbit,
                "relorbit": args.relorbit,
                "title": args.filename,
                "timeliness": args.timeliness,
            }
        else:
            _query = {
                "dtstart": args.dtstart,
                "dtend": args.dtend,
                "bbox": args.bbox,
                "geo": args.geo,
                "sat": args.sat,
                "sort": args.sort,
                "cycle": args.cycle,
                "orbit": args.orbit,
                "relorbit": args.relorbit,
                "title": args.filename,
                "timeliness": args.timeliness,
            }
        query = {key: value for key, value in _query.items() if value is not None}
        limit = args.limit
        bbox = query.pop("bbox", None)
        if bbox is not None:
            query["bbox"] = ",".join(map(str, bbox))
        products_query = collection.search(**query)
        products = itertools.islice(products_query, limit)
        products_count = len(products_query)

        if products_count > limit and limit == 10:
            # show a warning through stderr only when more than 10
            # products would be shown and limit keyword is not used.
            logger.error(f"By default, only 10 of {products_count} products are displayed.")
            logger.error("Please use --limit to increase the number of products if necessary.")

        if products_count > 10000:
            logger.error(
                "Notice: EUMETSATs DataStore APIs allow a maximum of 10.000 items in a single request. If more than 10.000 items are needed, please split your requests."
            )

        for product in products:
            CRLF = "\r\n"
            logger.info(str(product).replace(CRLF, "-"))


def slx_run(args: Dict[str, Any]) -> int:
    if args["--test"]:
        return slx_test_run(args)

    credentials = args.pop("credentials")
    if credentials:
        token = eumdac.AccessToken(credentials)
    else:
        token = eumdac.AccessToken(load_credentials(None))
    datastore = eumdac.DataStore(token)
    datatailor = eumdac.DataTailor(token)

    app = SlxDtApp(datastore, datatailor, args)
    try:
        return app.run()
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, AngrySigIntHandler())
        logger.info("Received request to shut down.")
        logger.info("Finishing Threads..")
        app.shutdown()
        logger.info("Good Bye.")
        raise
    except Exception as e:
        logger.critical(f"Unexpected exception: {str(e)}")
        raise


def slx_test_run(args: Dict[str, Any]) -> int:
    datastore = FakeDataStore()
    datatailor = FakeDataTailor()
    app = SlxDtApp(datastore, datatailor, args)
    return app.run()


def slx_tailor(args: argparse.Namespace) -> int:

    args_d = {
        "--verbose": args.verbose,
        "--collection": args.collection,
        "--product": args.product,
        "<start>": None,
        "<stop>": None,
        "--output_dir": args.output_dir,
        "--chain": args.tailor,
        "--file-pattern": args.entry,
        "list-orders": None,
        "status": None,
        "resume": None,
        "repeat": None,
        "credentials": args.credentials,
        "--test": args.test,
    }
    if args.time_range and len(args.time_range) > 1:
        args_d.update(
            {
                "<start>": args.time_range[0],
                "<stop>": args.time_range[1],
            }
        )
    else:
        if args.product is None:
            raise ValueError("Please provide either products or a time-range!")

    return slx_run(args_d)


def slx_order(args: argparse.Namespace) -> int:
    commands = {
        "list-orders": "list" == args.order_command,
        "status": "status" == args.order_command,
        "resume": "resume" == args.order_command,
        "repeat": "restart" == args.order_command,
    }
    if args.order_command != "list":
        commands["<order_name>"] = args.order_id
    args_d = {
        "--verbose": args.verbose,
        "--collection": None,
        "--product": None,
        "<start>": None,
        "<stop>": None,
        "--output_dir": None,
        "--chain": None,
        "credentials": args.credentials,
        **commands,
    }
    return slx_run(args_d)


def subscribe_list_subscriptions(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    subscriptions = datastore.subscriptions
    if not subscriptions:
        logger.error("No subscriptions registered")
    else:
        logger.info(
            "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                "Subscription ID", "Status", "Collection", "Area of interest", "Listener URL"
            )
        )
        logger.info(
            "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                "----------------------------------------",
                "--------",
                "-------------------------",
                "--------------------",
                "--------------------",
            )
        )
        for subscription in datastore.subscriptions:
            lines = [
                str(subscription),
                str(subscription.status),
                str(subscription.collection),
                str(subscription.area_of_interest),
                str(subscription.url),
            ]
            logger.info(
                "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                    lines[0], lines[1], lines[2], lines[3], lines[4]
                )
            )


def subscribe_create_subscriptions(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    collection = datastore.get_collection(args.collection)
    try:
        subscription = datastore.new_subscription(
            collection, args.url, area_of_interest=args.area_of_interest
        )
        logger.info(
            "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                "Subscription ID", "Status", "Collection", "Area of interest", "Listener URL"
            )
        )
        logger.info(
            "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                "----------------------------------------",
                "--------",
                "-------------------------",
                "--------------------",
                "--------------------",
            )
        )
        lines = [
            str(subscription),
            str(subscription.status),
            str(subscription.collection),
            str(subscription.area_of_interest),
            str(subscription.url),
        ]
        logger.info(
            "{:<40} {:<8} {:<25} {:<20} {:<20}".format(
                lines[0], lines[1], lines[2], lines[3], lines[4]
            )
        )
    except requests.exceptions.HTTPError as exception:
        if exception.response.status_code >= 400 and exception.response.status_code < 500:
            report_request_error(
                exception.response, "Please provide a correct collection and URL. See below:"
            )
        elif exception.response.status_code >= 500:
            report_request_error(
                exception.response, "There was an issue on server side. See below:"
            )


def subscribe_delete_subscriptions(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    for subscription_id in args.sub_ids:
        try:
            subscription = datastore.get_subscription(subscription_id)
            subscription.delete()
            logger.info(f"Deleted subscription {subscription_id}")
        except requests.exceptions.HTTPError as exception:
            if exception.response.status_code >= 400 and exception.response.status_code < 500:
                report_request_error(
                    exception.response, "Subscription ID does not seem to be a valid. See below:"
                )
            elif exception.response.status_code >= 500:
                report_request_error(
                    exception.response, "There was an issue on server side. See below:"
                )


def tailor_post_job(args: argparse.Namespace) -> None:
    from eumdac.tailor_models import Chain

    token = eumdac.AccessToken(args.credentials)
    datastore = eumdac.DataStore(token)
    datatailor = eumdac.DataTailor(token)
    collection_id = args.collection
    product_ids = args.product
    chain_file = args.chain

    if not args.collection or not args.product or not args.chain:
        raise ValueError("Please provide collection ID, product ID and a chain file!")
    with open(chain_file, "r") as file:
        chain = yaml.safe_load(file)
    chain = Chain(**chain)
    products = [datastore.get_product(collection_id, product_id) for product_id in product_ids]
    try:
        customisation = datatailor.new_customisations(products, chain=chain)
        jobidsToStr = "\n".join([str(jobid) for jobid in customisation])
        logger.info("Customisation(s) has been started.")
        logger.info(jobidsToStr)
    except requests.exceptions.HTTPError as exception:
        if exception.response.status_code >= 400 and exception.response.status_code < 500:
            report_request_error(
                exception.response,
                "Collection ID and/or Product ID does not seem to be a valid. See below:",
            )
        elif exception.response.status_code >= 500:
            report_request_error(
                exception.response, "There was an issue on server side. See below:"
            )


def tailor_list_customisations(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)
    try:
        customisations = datatailor.customisations
        if not customisations:
            logger.error("No customisations available")
        else:
            logger.info(
                "{:<10} {:<8} {:<10} {:<20}".format("Job ID", "Status", "Product", "Creation Time")
            )
            logger.info(
                "{:<10} {:<8} {:<10} {:<20}".format(
                    "----------", "--------", "----------", "--------------------"
                )
            )
            for customisation in datatailor.customisations:
                lines = [
                    str(customisation),
                    customisation.status,
                    customisation.product_type,
                    str(customisation.creation_time),
                ]
                logger.info(
                    "{:<10} {:<8} {:<10} {:<20}".format(lines[0], lines[1], lines[2], lines[3])
                )
    except requests.exceptions.HTTPError as exception:
        report_request_error(exception.response)


def tailor_show_status(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)
    if args.verbose:
        logger.info(
            "{:<10} {:<8} {:<10} {:<20}".format("Job ID", "Status", "Product", "Creation Time")
        )
        logger.info(
            "{:<10} {:<8} {:<10} {:<20}".format(
                "----------", "--------", "----------", "--------------------"
            )
        )
        for customisation_id in args.job_ids:
            try:
                customisation = datatailor.get_customisation(customisation_id)
                lines = [
                    str(customisation),
                    customisation.status,
                    customisation.product_type,
                    str(customisation.creation_time),
                ]
                logger.info(
                    "{:<10} {:<8} {:<10} {:<20}".format(lines[0], lines[1], lines[2], lines[3])
                )
            except requests.exceptions.HTTPError as exception:
                if exception.response.status_code >= 400 and exception.response.status_code < 500:
                    report_request_error(
                        exception.response,
                        f"{customisation_id} does not seem to be a valid job id. See below:",
                    )
                elif exception.response.status_code >= 500:
                    report_request_error(
                        exception.response, "There was an issue on server side. See below:"
                    )
    else:
        for customisation_id in args.job_ids:
            try:
                customisation = datatailor.get_customisation(customisation_id)
                logger.info(customisation.status)
            except requests.exceptions.HTTPError as exception:
                if exception.response.status_code >= 400 and exception.response.status_code < 500:
                    report_request_error(
                        exception.response,
                        f"{customisation_id} does not seem to be a valid job id. See below:",
                    )
                elif exception.response.status_code >= 500:
                    report_request_error(
                        exception.response, "There was an issue on server side. See below:"
                    )


def tailor_get_log(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)
    try:
        customisation = datatailor.get_customisation(args.job_id)
        logger.info(customisation.logfile)
    except requests.exceptions.HTTPError as exception:
        if exception.response.status_code >= 400 and exception.response.status_code < 500:
            report_request_error(
                exception.response, f"{args.job_id} does not seem to be a valid job id. See below:"
            )
        elif exception.response.status_code >= 500:
            report_request_error(
                exception.response, "There was an issue on server side. See below:"
            )


def tailor_quota(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)
    user_name = datatailor.user_info["username"]
    quota_info = datatailor.quota["data"][user_name]
    if args.verbose:
        print(f"Usage: {round(quota_info['space_usage'] / 1024, 1)} Gb")
        print(f"Percentage: {round(quota_info['space_usage_percentage'], 1)}%")
        print(f"Available: {round(quota_info['user_quota'] / 1024, 1)} Gb")
        print(f"Workspace usage: {round(quota_info['workspace_dir_size'] / 1024, 1)} Gb")
        print(f"Logs space usage: {round(quota_info['log_dir_size'], 3)} Mb")
        print(f"Output usage: {round(quota_info['output_dir_size'], 1)} Mb")
        print(f"Jobs: {quota_info['nr_customisations']}")
    else:
        print(f"Usage: {round(quota_info['space_usage'] / 1024, 1)} Gb")
        print(f"Percentage: {round(quota_info['space_usage_percentage'], 1)}%")


def tailor_delete_jobs(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)
    for customisation_id in args.job_ids:
        customisation = datatailor.get_customisation(customisation_id)
        try:
            customisation.delete()
            logger.info(f"Customisation {customisation_id} has been deleted.")
        except requests.exceptions.HTTPError as exception:
            if exception.response.status_code >= 400:
                report_request_error(
                    exception.response,
                    f"{customisation_id} does not seem to be a valid job id or there was an issue on server side. See below:",
                )


def tailor_cancel_jobs(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)

    for customisation_id in args.job_ids:
        customisation = datatailor.get_customisation(customisation_id)
        try:
            customisation.kill()
            logger.info(f"Customisation {customisation_id} has been cancelled.")
        except requests.exceptions.HTTPError as exception:
            if exception.response.status_code >= 400 and exception.response.status_code < 500:
                report_request_error(
                    exception.response,
                    f"{customisation_id} is already cancelled or job id is invalid. See below:",
                )
            elif exception.response.status_code >= 500:
                report_request_error(
                    exception.response, "There was an issue on server side. See below:"
                )


def tailor_clear_jobs(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    datatailor = eumdac.DataTailor(token)

    jobs_to_clean = args.job_ids

    if args.all and len(args.job_ids) > 0:
        logger.info(
            "All flag provided. Ignoring the provided customization IDs and clearing all jobs"
        )

    if args.all:
        # Fetch all job ids
        jobs_to_clean = datatailor.customisations

    for customisation in jobs_to_clean:
        # If we are provided a job id, get the customisation
        if isinstance(customisation, str):
            customisation_id = customisation
            customisation = datatailor.get_customisation(customisation)
        else:
            customisation_id = customisation._id

        try:
            if (
                customisation.status == "QUEUED"
                or customisation.status == "RUNNING"
                or customisation.status == "INACTIVE"
            ):
                customisation.kill()
                logger.info(f"Customisation {customisation_id} has been cancelled.")
        except requests.exceptions.HTTPError as exception:
            if exception.response.status_code >= 400 and exception.response.status_code < 500:
                report_request_error(
                    exception.response,
                    f"{customisation_id} is already cancelled or job id is invalid. See below:",
                )
            elif exception.response.status_code >= 500:
                report_request_error(
                    exception.response, "There was an issue on server side. See below:"
                )
        try:
            customisation.delete()
            logger.info(f"Customisation {customisation_id} has been deleted.")
        except requests.exceptions.HTTPError as exception:
            report_request_error(
                exception.response,
                f"{customisation_id} does not seem to be a valid job id or there was an issue on server side. See below:",
            )


def tailor_download(args: argparse.Namespace) -> None:
    token = eumdac.AccessToken(args.credentials)
    # for customisation_id in customisation_ids:  # type: ignore[union-attr]
    customisation_id = args.job_id
    url = "https://api.eumetsat.int/epcs/customisations/" + customisation_id
    response = requests.get(
        url,
        headers={
            "Authorization": "Bearer {}".format(token),
            "referer": __documentation__,
            "User-Agent": str(__title__ + "/" + __version__),
        },
    )
    if response.status_code == 200:
        results = response.json()[customisation_id]["output_products"]

        # Create output path if it does not exist
        logger.info(f"Output directory: {os.path.abspath(args.output_dir)}")
        if not os.path.exists(args.output_dir):
            logger.info(f"Output directory {args.output_dir} does not exist. It will be created.")
            os.makedirs(args.output_dir)

        # Download all the output files into the output path
        logger.info(f"Downloading {len(results)} output products")
        for result in results:
            logger.info("Downloading " + os.path.basename(result))
            url = "https://api.eumetsat.int/epcs/download?path=" + result
            response = requests.get(
                url,
                headers={
                    "Authorization": "Bearer {}".format(token),
                    "referer": __documentation__,
                    "User-Agent": str(__title__ + "/" + __version__),
                },
            )
            output = args.output_dir
            if response.status_code == 200:
                product_path = os.path.join(output, os.path.basename(result))
                open(product_path, "wb").write(response.content)
                logger.info(f"{os.path.basename(result)} has been downloaded.")
            else:
                report_request_error(
                    response, f"{os.path.basename(result)} couldn't be downloaded:"
                )
    elif response.status_code >= 400 and response.status_code < 500:
        report_request_error(
            response, f"{customisation_id} does not seem to be a valid job id. See below:"
        )
    elif response.status_code >= 500:
        report_request_error(response)


def report_request_error(response: requests.Response, message: Optional[str] = None) -> None:
    if response is None:
        if not message:
            logger.error("An unexpected error has occurred.")
        else:
            logger.error(message)
        return

    if message is None:
        if response.status_code >= 400 and response.status_code < 500:
            message = "The provided inputs were not accepted by the server. See below:"
        elif response.status_code >= 500:
            message = "There was an issue on server side. See below:"
        else:
            message = "An error occurred. See below:"
    logger.error(message)
    logger.error(f"{response.status_code} - {response.text}")


class TailorHelpAction(argparse.Action):
    def __call__(self, parser: argparse.ArgumentParser, *args: Any, **kwargs: Any) -> None:
        # Print the help if the command has 2 args,
        # meaning it's just $ eumdac tailor
        if len(sys.argv) == 2:
            parser.print_help()
            parser.exit()


def cli(command_line: Optional[Sequence[str]] = None) -> None:
    # append piped args
    if not sys.stdin.isatty():
        sys.argv.extend(shlex.split(sys.stdin.read()))

    init_logger()

    # main parser
    parser = argparse.ArgumentParser(description=__doc__, fromfile_prefix_chars="@")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=f"%(prog)s {eumdac.__version__}")
    parser.add_argument(
        "--set-credentials",
        nargs=2,
        action=SetCredentials,
        help=(
            "permanently set consumer key and secret and exit, "
            "see https://api.eumetsat.int/api-key"
        ),
        metavar=("ConsumerKey", "ConsumerSecret"),
        dest="credentials",
    )
    parser.add_argument("--debug", help="show backtrace for errors", action="store_true")

    common_parser = argparse.ArgumentParser(add_help=False)
    common_parser.add_argument("--test", action="store_true")
    common_parser.add_argument("-v", "--verbose", action="store_true")

    subparsers = parser.add_subparsers(dest="command", action=CommandAction)

    # describe parser
    parser_describe = subparsers.add_parser(
        "describe",
        help="describe a collection or product",
        epilog="example: %(prog)s -c EO:EUM:DAT:MSG:HRSEVIRI",
        parents=[common_parser],
    )
    parser_describe.add_argument(
        "-c", "--collection", help="collection to describe", metavar="CollectionId"
    )
    parser_describe.add_argument("-p", "--product", help="product to describe", metavar="ProductId")
    parser_describe.add_argument(
        "--credentials",
        nargs=2,
        default=argparse.SUPPRESS,
        help="consumer key and secret, see https://api.eumetsat.int/api-key",
        metavar=("ConsumerKey", "ConsumerSecret"),
    )
    parser_describe.set_defaults(func=describe)

    # search parser
    parser_search = subparsers.add_parser(
        "search",
        help="search for products at the collection level",
        epilog="example: %(prog)s -s 2020-03-01 -e 2020-03-15T12:15 -c EO:EUM:DAT:MSG:CLM",
        parents=[common_parser],
    )
    parser_search.add_argument(
        "-c", "--collection", nargs="+", help="collection ID(s)", required=True
    )
    parser_search.add_argument(
        "-s",
        "--start",
        type=datetime.fromisoformat,
        help="UTC start date e.g. 2002-12-21T12:30:15",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
        dest="dtstart",
    )
    parser_search.add_argument(
        "-e",
        "--end",
        type=datetime.fromisoformat,
        help="UTC end date e.g. 2002-12-21T12:30:15",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
        dest="dtend",
    )
    parser_search.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("W", "S", "E", "N"),
        help="filter by bounding box, the box is defined in EPSG:4326 decimal degrees",
    )
    parser_search.add_argument(
        "--time-range",
        nargs=2,
        type=datetime.fromisoformat,
        help="convenience search on UTC time range",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
    )
    parser_search.add_argument(
        "--geometry",
        help="filter by geometry, a custom geomtery in a EPSG:4326 decimal degrees.",
        dest="geo",
    )
    parser_search.add_argument(
        "--cycle",
        help="filter by cycle number, must be a positive integer.",
        dest="cycle",
        type=int,
    )
    parser_search.add_argument(
        "--orbit",
        help="filter by orbit number, must be a positive integer.",
        dest="orbit",
        type=int,
    )
    parser_search.add_argument(
        "--relorbit",
        help="filter by relative orbit number, must be a positive integer.",
        dest="relorbit",
        type=int,
    )
    parser_search.add_argument(
        "--filename",
        help="Can be used to define a wildcard search on the product title (product identifier), use set notation as OR and space as AND operator between multiple search terms.",
        dest="filename",
        type=str,
    )
    parser_search.add_argument(
        "--timeliness", help="filter by timeliness", dest="timeliness", choices=["NT", "NR", "ST"]
    )
    parser_search.add_argument("--satellite", help="filter by satellite", dest="sat")
    parser_search.add_argument("--sort", help="sort results")
    parser_search.add_argument(
        "--limit", type=int, help="Max Items to return, default = %(default)s", default=10
    )
    parser_search.add_argument(
        "--credentials",
        nargs=2,
        default=argparse.SUPPRESS,
        help="consumer key and secret, see https://api.eumetsat.int/api-key",
        metavar=("ConsumerKey", "ConsumerSecret"),
    )
    parser_search.set_defaults(func=search)

    parser_download = subparsers.add_parser(
        "download",
        help="download product(s) from a collection",
        parents=[common_parser],
    )
    parser_download.add_argument("-c", "--collection", help="collection ID", required=True)
    parser_download.add_argument("-p", "--product", nargs="*", help="product ID(s)")
    parser_download.add_argument(
        "-o",
        "--output-dir",
        type=pathlib.Path,
        help="path to output directory, default CWD",
        metavar="DIR",
        default=pathlib.Path.cwd(),
    )
    parser_download.add_argument(
        "--entry", nargs="+", help="shell-style wildcard pattern(s) to filter product files"
    )
    parser_download.add_argument(
        "-s",
        "--start",
        type=datetime.fromisoformat,
        help="UTC start date e.g. 2002-12-21T12:30:15",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
        dest="dtstart",
    )
    parser_download.add_argument(
        "-e",
        "--end",
        type=datetime.fromisoformat,
        help="UTC end date e.g. 2002-12-21T12:30:15",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
        dest="dtend",
    )
    parser_download.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("W", "S", "E", "N"),
        help="filter by bounding box, the box is defined in EPSG:4326 decimal degrees",
    )
    parser_download.add_argument(
        "--geometry",
        help="filter by geometry, a custom geomtery in a EPSG:4326 decimal degrees.",
        dest="geo",
    )
    parser_download.add_argument(
        "--cycle",
        help="filter by cycle number, must be a positive integer.",
        dest="cycle",
        type=int,
    )
    parser_download.add_argument(
        "--orbit",
        help="filter by orbit number, must be a positive integer.",
        dest="orbit",
        type=int,
    )
    parser_download.add_argument(
        "--relorbit",
        help="filter by relative orbit number, must be a positive integer.",
        dest="relorbit",
        type=int,
    )
    parser_download.add_argument(
        "--timeliness", help="filter by timeliness", dest="timeliness", choices=["NT", "NR", "ST"]
    )
    parser_download.add_argument("--satellite", help="filter by satellite", dest="sat")
    parser_download.add_argument("--sort", help="sort results")
    parser_download.add_argument(
        "--limit", type=int, help="Max Items to return, default = %(default)s", default=10
    )
    parser_download.add_argument(
        "--time-range",
        nargs=2,
        type=datetime.fromisoformat,
        help="convenience search on UTC time range",
        metavar="YYYY-MM-DD[THH[:MM[:SS]]]",
    )
    parser_download.add_argument(
        "--credentials",
        nargs=2,
        default=argparse.SUPPRESS,
        help="consumer key and secret, see https://api.eumetsat.int/api-key",
        metavar=("ConsumerKey", "ConsumerSecret"),
    )
    parser_download.add_argument(
        "--tailor", help="Chain file for tailoring prior to downloading", metavar="CHAINYML"
    )
    parser_download.set_defaults(func=slx_tailor)

    # subscribe parser
    parser_subscribe = subparsers.add_parser(
        "subscribe",
        help="subscribe a server for a collection",
        parents=[common_parser],
    )
    parser_subscribe.add_argument(
        dest="print_help", nargs=0, action=TailorHelpAction, help=argparse.SUPPRESS
    )

    subscribe_subparsers = parser_subscribe.add_subparsers(dest="subscribe-command")

    subscribe_list_parser = subscribe_subparsers.add_parser(
        "list",
        description="List subscriptions from Data Store",
        help="List subscriptions from Data Store",
        parents=[common_parser],
    )
    subscribe_list_parser.set_defaults(func=subscribe_list_subscriptions)

    subscribe_create_parser = subscribe_subparsers.add_parser(
        "create",
        description="Create a new subscription for Data Store",
        help="Create a new subscription for Data Store",
        parents=[common_parser],
    )
    subscribe_create_parser.add_argument("-c", "--collection", help="collection ID", required=True)
    subscribe_create_parser.add_argument(
        "-u", "--url", help="public URL of the listener server", required=True
    )
    subscribe_create_parser.add_argument(
        "--area-of-interest",
        help="area of interest, a custom geomtery in a EPSG:4326 decimal degrees.",
    )
    subscribe_create_parser.set_defaults(func=subscribe_create_subscriptions)

    subscribe_delete_parser = subscribe_subparsers.add_parser(
        "delete",
        description="Delete subscriptions from Data Store",
        help="Delete subscriptions from Data Store",
        parents=[common_parser],
    )
    subscribe_delete_parser.add_argument("sub_ids", help="Subscription ID", type=str, nargs="+")
    subscribe_delete_parser.set_defaults(func=subscribe_delete_subscriptions)

    parser_subscribe.add_argument(
        "--credentials",
        nargs=2,
        default=argparse.SUPPRESS,
        help="consumer key and secret, see https://api.eumetsat.int/api-key",
        metavar=("ConsumerKey", "ConsumerSecret"),
    )

    # tailor parser
    parser_tailor = subparsers.add_parser(
        "tailor",
        description="Manage Data Tailor customisations",
        help="tailoring product(s) from collection",
        parents=[common_parser],
    )
    parser_tailor.add_argument(
        dest="print_help", nargs=0, action=TailorHelpAction, help=argparse.SUPPRESS
    )
    tailor_subparsers = parser_tailor.add_subparsers(dest="tailor-command")

    tailor_post_parser = tailor_subparsers.add_parser(
        "post",
        description="Posts a new customisation job into Data Tailor",
        help="Posts a new customisation job into Data Tailor",
        parents=[common_parser],
    )
    tailor_post_parser.add_argument("-c", "--collection", help="collection ID")
    tailor_post_parser.add_argument("-p", "--product", nargs="+", help="product ID(s)")
    tailor_post_parser.add_argument(
        "--chain",
        help="define a chain for customisation",
        metavar="chain",
    )
    tailor_post_parser.set_defaults(func=tailor_post_job)

    tailor_list_parser = tailor_subparsers.add_parser(
        "list",
        help="list customisations",
        parents=[common_parser],
    )
    tailor_list_parser.set_defaults(func=tailor_list_customisations)

    tailor_status_parser = tailor_subparsers.add_parser(
        "status",
        description="(DESC) Gets the status of one (or more) customisations",
        help="Get status of customisation",
        parents=[common_parser],
    )
    tailor_status_parser.add_argument("job_ids", metavar="Customisation ID", type=str, nargs="+")
    tailor_status_parser.set_defaults(func=tailor_show_status)

    tailor_log_parser = tailor_subparsers.add_parser(
        "log",
        help="Get the log of a customisation",
        parents=[common_parser],
    )
    tailor_log_parser.add_argument(
        "job_id", metavar="Customisation ID", type=str, help="Customisation ID"
    )
    tailor_log_parser.set_defaults(func=tailor_get_log)

    tailor_quota_parser = tailor_subparsers.add_parser("quota", help="Get the quota of user", parents=[common_parser])
    tailor_quota_parser.add_argument(
        "-v", "--verbose", help="Show all details of quota", action="store_true"
    )
    tailor_quota_parser.set_defaults(func=tailor_quota)

    tailor_delete_parser = tailor_subparsers.add_parser(
        "delete",
        description="Delete finished customisations",
        help="Delete finished customisations",
        parents=[common_parser],
    )
    tailor_delete_parser.add_argument("job_ids", metavar="Customisation ID", type=str, nargs="+")
    tailor_delete_parser.set_defaults(func=tailor_delete_jobs)

    tailor_cancel_parser = tailor_subparsers.add_parser(
        "cancel",
        description="Cancel QUEUED, RUNNING or INACTIVE customisations",
        help="Cancel QUEUED, RUNNING or INACTIVE customisations",
        parents=[common_parser],
    )
    tailor_cancel_parser.add_argument("job_ids", metavar="Customisation ID", type=str, nargs="+")
    tailor_cancel_parser.set_defaults(func=tailor_cancel_jobs)

    tailor_clean_parser = tailor_subparsers.add_parser(
        "clean",
        description="Remove customisations in any state",
        help="Remove customisations in any state",
        parents=[common_parser],
    )
    tailor_clean_parser.add_argument("job_ids", metavar="Customisation ID", type=str, nargs="*")
    tailor_clean_parser.add_argument("--all", help="Clean all customisations", action="store_true")
    tailor_clean_parser.set_defaults(func=tailor_clear_jobs)

    tailor_download_parser = tailor_subparsers.add_parser(
        "download",
        help="Download the output of a customisation",
        parents=[common_parser],
    )
    tailor_download_parser.add_argument(
        "job_id", metavar="Customisation ID", type=str, help="Customisation ID"
    )
    tailor_download_parser.add_argument(
        "-o",
        "--output-dir",
        type=pathlib.Path,
        help="path to output directory, default CWD",
        metavar="DIR",
        default=pathlib.Path.cwd(),
    )
    tailor_download_parser.set_defaults(func=tailor_download)

    parser_tailor.add_argument(
        "--credentials",
        nargs=2,
        default=argparse.SUPPRESS,
        help="consumer key and secret, see https://api.eumetsat.int/api-key",
        metavar=("ConsumerKey", "ConsumerSecret"),
    )

    #  Order parser
    parser_order = subparsers.add_parser(
        "order",
        description="Manage Data Tailor orders",
        help="manage orders",
        parents=[common_parser],
    )
    parser_order.add_argument(
        dest="print_help", nargs=0, action=TailorHelpAction, help=argparse.SUPPRESS
    )
    order_subparsers = parser_order.add_subparsers(dest="order_command")
    order_parsers = {}
    for action in ["restart", "status", "resume"]:
        subparser = order_subparsers.add_parser(
            action,
            description=f"Order {action}",
            parents=[common_parser],
        )
        subparser.add_argument("order_id", metavar="ORDERID", nargs="?", default="latest")
        subparser.set_defaults(func=slx_order)
        order_parsers[action] = subparser

    order_parsers["list"] = order_subparsers.add_parser(
        "list",
        description="Order list",
        parents=[common_parser],
    )
    order_parsers["list"].set_defaults(func=slx_order)

    args = parser.parse_args(command_line)
    if args.verbose:
        init_logger("DEBUG")
    else:
        init_logger("INFO")
    if args.command:
        if args.test:
            return args.func(args)

        try:
            args.func(args)
        except KeyboardInterrupt:
            # Ignoring KeyboardInterrupts to allow for clean CTRL+C-ing
            pass
        except Exception as error:
            if args.debug:
                raise
            logger.error(str(error))
            parser.error(str(error))
    else:
        parser.print_help()
