"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | (-p <product_id>)...) --output_dir=<out_dir> [--chain=<chain>] [--verbose]
    slx_dt resume <order_name> [--verbose]
    slx_dt resume-latest [--verbose]
    slx_dt repeat <order_name> [--verbose]
    slx_dt status <order_name> [--verbose]
    slx_dt list-orders [--verbose]

Options:
  -h --help     Show this screen.
  --version     Show version.
  -c <collection_id> --collection=<collection_id>
  -p <product_id> --product=<product_id>
  --chain=<chain>
  -o <out_dir> --output_dir=<out_dir>
  -r <order_name> --resume=<order_name>
  repeat <order_name>
  resume <order_name>
  resume-latest
  --status=<order_name>
  -l --list-orders
  --verbose     Increase logging level
"""
import concurrent
import os
import sys
import re
import requests
import shutil
import tempfile
import threading
import time
import yaml

import traceback
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import *
from concurrent.futures import Future

from dateutil.parser import parse
from docopt import docopt

import eumdac

from eumdac.errors import (
    EumdacError,
    FatalEumdacError,
    ExceedingNumberOfCustomisationsEumdacError,
    CustomisationError,
    UnableToGetCustomisationError,
)
from eumdac.tailor_models import Chain
from eumdac.order import (
    all_order_filenames,
    get_order_dir,
    Order,
    latest_order_file,
    new_order_filename,
)
from eumdac.errors import check_error_response

from eumdac.datatailor import DataTailor
from eumdac.product import Product
from eumdac.customisation import Customisation
from eumdac.datastore import DataStore
from eumdac.order import Order
from eumdac.token import AccessToken
from eumdac.logging import logger, init_logger


class CustomisationProduct:
    def __init__(self, customisation: Customisation, product: Product):
        self.customisation = customisation
        self.product = product
        self._cancellationToken = False

    def __str__(self) -> str:
        return f"{self.customisation._id}: {self.product._id}"

    def cancel(self) -> None:
        self._cancellationToken = True

    def get_cancel(self) -> bool:
        return self._cancellationToken


class FailedStateTransitionError(Exception):
    def __init__(self, msg: str, faillog: str):
        self.faillog = faillog
        super().__init__(msg)

    def find_lines(self, search_string: str) -> Generator[str, None, None]:
        if self.faillog:
            for l in self.faillog.splitlines():
                if search_string in l:
                    result_text = l.split(" - ")[-1]
                    yield result_text

    def check_error_log_fatal(self) -> None:
        from eumdac.errors import fatal_error_responses

        for l in self.find_lines("ERROR"):
            print(l)


def main() -> None:
    try:
        slx_dt()
    except KeyboardInterrupt:
        logger.info("Shutting down. Good bye")
        sys.exit(130)
    except Exception as e:
        logger.critical("Unexpected exception: str(e)")
        traceback.print_exc()
        sys.exit(1)


def slx_dt() -> int:
    try:
        args = docopt(__doc__)
        if args["--verbose"]:
            init_logger("DEBUG")
        else:
            init_logger("INFO")

        logger.info("Starting eumdac")
        if args["list-orders"]:
            filenames = list(all_order_filenames())
            print(f"Found {len(filenames)} order(s)")
            for filename in filenames:
                print(f"\t{filename.stem}")
            return 0

        status_order_name = args["status"]
        if status_order_name:
            order_name = args["<order_name>"]
            order = Order(get_order_dir() / Path(f"{order_name}.yml"))
            status(order)
            return 0

        if args["--output_dir"]:
            output_dir = Path(args["--output_dir"])
            output_dir.mkdir(exist_ok=True)

        token = eumdac.AccessToken(load_credentials())
        datatailor = eumdac.DataTailor(token)

        if args["resume"]:
            order_name = args["<order_name>"]
            order = Order(get_order_dir() / Path(f"{order_name}.yml"))
            resume(order, token)
            return 0
        if args["repeat"]:
            order_name = args["<order_name>"]
            order = Order(get_order_dir() / Path(f"{order_name}.yml"))
            repeat(order, token)
            return 0

        if args["resume-latest"]:
            filenames = list(all_order_filenames())
            if len(filenames) > 0:
                order = Order(latest_order_file())
                print(f"Resuming {order}")
                resume(order, token)
                return 0
            else:
                print("No order file found.")
                return 1

        collection_id = args["--collection"]
        product_ids = args["--product"]
        start = args["<start>"]
        stop = args["<stop>"]

        datastore = eumdac.DataStore(token)
        collection = datastore.get_collection(collection_id)

        products: Iterable[Product] = []
        if all((start, stop)):
            try:
                # TODO: currently using parse, as it can parse a lot of formats
                start = parse(start)
                stop = parse(stop)
                products = collection.search(dtstart=start, dtend=stop)
            except TypeError:
                logger.error("Please provide valid start and stop time")
                return 1
        else:
            products = [datastore.get_product(collection_id, p_id) for p_id in product_ids]

        if args["--chain"]:
            chain_p = Path(args["--chain"])
            with chain_p.open("r", encoding="utf8") as file:
                chain = yaml.safe_load(file)
            chain = Chain(**chain)

            order_fn = new_order_filename()
            order = Order(order_fn)
            order.initialize(chain, products, output_dir)
            concurrent_download(
                products,
                order,
                output_dir,
                token,
                customization_add_func=lambda x: datatailor.new_customisation(x, chain),
                tailor_download_func=tailor_download,
            )
            return 0
        else:
            # plain download
            output_dir.mkdir(exist_ok=True)
            download(datastore, products, output_dir)
            return 0
    except FatalEumdacError as fee:
        logger.error(f"Fatal error during execution: {fee}")
        order.remote_delete_failed(datatailor)
        return 1


def load_credentials() -> Iterable[str]:
    config_dir = Path(os.getenv("EUMDAC_CONFIG_DIR", (Path.home() / ".eumdac")))
    credentials_path = config_dir / "credentials"
    content = credentials_path.read_text()
    match = re.match(r"(\w+),(\w+)$", content)
    if match is None:
        raise EumdacError(f'Corrupted file "{credentials_path}"! Please reset credentials!')
    return match.groups()


def concurrent_download(
    products: Iterable[Product],
    order: Order,
    output_dir: Path,
    token: AccessToken,
    customization_add_func: Callable[[Product], Customisation],
    tailor_download_func: Callable[
        [CustomisationProduct, Path, AccessToken, Order],
        Tuple[CustomisationProduct, Dict[str, str]],
    ],
    timeout: float = 600,
) -> None:
    customisationproduct_futures: List[Future[Any]] = []
    download_futures = []

    failed_customisations = []

    order_dict = order.deserialize()
    if "max_workers" in order_dict:
        max_workers = order_dict["max_workers"]
    else:
        max_workers = 3
    server_state_executor = ThreadPoolExecutor(max_workers=max_workers)
    download_executor = ThreadPoolExecutor(max_workers=2)
    wfs = []
    done_customisationproducts = []
    for product in products:
        wait_for_success = WaitForSuccess(order, timeout=timeout)
        customisationproduct_futures.append(
            server_state_executor.submit(
                wait_for_done_customisation,
                wait_for_success,
                product,
                customization_add_func=customization_add_func,
            )
        )
        wfs.append(wait_for_success)

    try:
        while customisationproduct_futures:
            done_concurrent_futures: List[Future[Any]] = []
            not_done_concurrent_futures: List[Future[Any]] = customisationproduct_futures
            try:
                (done_concurrent_futures, not_done_concurrent_futures,) = [
                    list(x)
                    for x in concurrent.futures.wait(
                        customisationproduct_futures,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                        timeout=None,
                    )
                ]
                for future in done_concurrent_futures:
                    customisationproduct_futures.remove(future)
            except concurrent.futures.TimeoutError:
                # TODO: handle global timeout for all customisations
                pass

            # at this point done_concurrent_futures contain all finished customisations
            # now check if they failed and submit a task to download the result if success
            for done_future in done_concurrent_futures:
                try:
                    completed_customisationproduct = done_future.result()
                    done_customisationproducts.append(completed_customisationproduct)
                except FatalEumdacError as fatal_eumdac_error:
                    for future in customisationproduct_futures:
                        future.cancel()
                    server_state_executor.shutdown(wait=True)
                    if fatal_eumdac_error.extra_info:
                        logger.error(
                            f"Fatal error: {fatal_eumdac_error} - {fatal_eumdac_error.extra_info['title']}: {fatal_eumdac_error.extra_info['description']}"
                        )
                    else:
                        logger.error(f"Fatal error: {fatal_eumdac_error}")
                    raise
                except CustomisationTimeoutError as te:
                    logger.error(f"{completed_customisationproduct} timed out: {te}")
                    failed_customisations.append(completed_customisationproduct)
                    continue
                except Exception as exc:
                    logger.error(f"{done_future} failed: {exc}")
                    failed_customisations.append(done_future)
                    continue

                if completed_customisationproduct:
                    logger.info(
                        f"{completed_customisationproduct} processed and ready to download."
                    )
                    download_futures.append(
                        download_executor.submit(
                            download_run,
                            tailor_download_func,
                            completed_customisationproduct,
                            output_dir,
                            token,
                            order,
                        )
                    )
                else:
                    logger.warning(f"Serverside failure. Maximum retries reached. Aborting.")
        _ = concurrent.futures.wait(download_futures, return_when=concurrent.futures.ALL_COMPLETED)
    except KeyboardInterrupt:
        for future in customisationproduct_futures:
            if future:
                future.cancel()
        for future in download_futures:
            if future:
                future.cancel()
        for cp in done_customisationproducts:
            if cp:
                cp.cancel()
        for wf in wfs:
            if wf:
                wf.terminate()
        server_state_executor.shutdown(wait=False)
        download_executor.shutdown(wait=False)

        raise


def download_run(
    tailor_download_func: Callable[
        [CustomisationProduct, Path, AccessToken, Order],
        Tuple[CustomisationProduct, Dict[str, str]],
    ],
    completed_customisationproduct: CustomisationProduct,
    output_dir: Path,
    token: AccessToken,
    order: Order,
) -> None:
    final_customisationproduct, download_states = tailor_download_func(
        completed_customisationproduct, output_dir, token, order
    )

    # delete serverside customisation on success
    if "DOWNLOAD_ERROR" not in download_states.values():
        logger.info(
            f"{completed_customisationproduct} downloaded successfully. Deleting customisation."
        )
        final_customisationproduct.customisation.delete()
    else:
        logger.warning(f"{completed_customisationproduct} download failed. Keeping customisation.")


fatal_error_logs = {
    "ERROR": ["invalid", "INTERNAL ERROR"],
}


def check_invalid_state_transition_changelog(error: FailedStateTransitionError) -> None:
    # find messages containing errors
    for severity, filters in fatal_error_logs.items():
        for line in error.find_lines(severity):
            if any(filter in line for filter in filters):
                desc = {"status": 200, "title": severity, "description": line}
                raise FatalEumdacError(EumdacError(line, desc))


def add_customisation(
    product: Product,
    add_func: Callable[[Product], Customisation],
    order: Order,
    max_retries: int = 10,
    wait: timedelta = timedelta(seconds=5.0),
) -> Customisation:
    retries = 0
    while True:
        if retries >= max_retries:
            raise CustomisationError(f"Could not add customisation after {retries} retries")
        try:
            return add_func(product)
            retries = 0
        except EumdacError as e:
            retries += 1
            try:
                check_error_response(e)
            except ExceedingNumberOfCustomisationsEumdacError as exceeding_number_error:
                order.set_num_workers(exceeding_number_error.number_of_customisations)

            logger.warning(f"{e}: Could not create customisation. Retry: {retries}")
            time.sleep(wait.total_seconds())


def tailor_download(
    customisationproduct: CustomisationProduct, output_dir: Path, token: AccessToken, order: Order
) -> Tuple[CustomisationProduct, Dict[str, str]]:
    customisation = customisationproduct.customisation
    results = customisation.outputs

    # Download all the output files into the output path
    download_states = {result: "OUTSTANDING" for result in results}
    order.update(
        customisation._id,
        customisationproduct.product._id,
        status=None,
        download_states=download_states,
    )
    for result in results:
        download_states[result] = "DOWNLOAD_ERROR"
        try:
            output = output_dir
            product_path = os.path.join(output, os.path.basename(result))
            if os.path.isfile(product_path):
                logger.info(f"Skipping download. File exists: {product_path}")
                download_states[result] = "DOWNLOADED"
            else:
                logger.info("Downloading " + os.path.basename(result))
                with tempfile.TemporaryFile() as prod_tmp_obj:
                    with customisation.stream_output_iter_content(result) as chunks:
                        for chunk in chunks:
                            if customisationproduct.get_cancel():
                                logger.info(f"Cancelling downloads for {customisation}")
                                return customisationproduct, download_states

                            prod_tmp_obj.write(chunk)
                        with open(product_path, "wb") as prod_obj:
                            shutil.copyfileobj(prod_tmp_obj, prod_obj)
                        logger.info(f"{os.path.basename(result)} has been downloaded.")
                        download_states[result] = "DOWNLOADED"
        except Exception as exc:
            logger.error(f"Error while downloading: {exc}")

        order.update(
            customisation._id,
            customisationproduct.product._id,
            status=None,
            download_states=download_states,
        )

    return customisationproduct, download_states


def repeat(order: Order, token: eumdac.AccessToken, output_dir: Optional[Path] = None) -> None:
    """trigger the repetition of the given order"""
    order_dict = order.deserialize()
    if not output_dir:
        output_dir = Path(order_dict["output_dir"])

    datastore = eumdac.DataStore(token)
    datatailor = eumdac.DataTailor(token)
    chain = Chain(**order_dict["chain"])
    products = []
    for p_id, p_info in order_dict["products_to_process"].items():
        products.append(datastore.get_product(p_info["col_id"], p_id))

    concurrent_download(
        products,
        order,
        output_dir,
        token,
        customization_add_func=lambda x: datatailor.new_customisation(x, chain),
        tailor_download_func=tailor_download,
    )


def state_query(
    p_id: str, p_info: Dict[str, Any], datatailor: DataTailor, datastore: DataStore
) -> Tuple[bool, Customisation, Product]:
    product = datastore.get_product(p_info["col_id"], p_id)
    customisation_id = p_info["customisation"]
    customisation = datatailor.get_customisation(customisation_id)
    success = False
    try:
        _ = customisation.status
        success = True
    except (CustomisationError, CustomisationTimeoutError) as ce:
        logger.warning(f"Could not restore customisation for {customisation_id}: {ce}")
        try:
            if customisation:
                customisation.delete()
        except:
            pass

    return success, customisation, product


def resume(order: Order, token: AccessToken, output_dir_arg: Optional[Path] = None) -> None:
    order_dict = order.deserialize()
    if not output_dir_arg:
        output_dir = order_dict["output_dir"]
    else:
        output_dir = output_dir_arg

    datastore = eumdac.DataStore(token)
    chain = Chain(**order_dict["chain"])
    datatailor = eumdac.DataTailor(token)

    # handle existing customisations
    customisations = []
    products_to_resume = []
    products_to_repeat = []

    # query all customisation states
    state_query_executor = ThreadPoolExecutor()
    success_customisation_product_futures = []
    for p_id, p_info in order_dict["products_to_process"].items():
        success_customisation_product_futures.append(
            state_query_executor.submit(state_query, p_id, p_info, datatailor, datastore)
        )

    done_success_customisation_product_futures, _ = concurrent.futures.wait(
        success_customisation_product_futures,
        return_when=concurrent.futures.ALL_COMPLETED,
    )
    for done_success_customisation_product_future in done_success_customisation_product_futures:
        (
            success,
            customisation,
            product,
        ) = done_success_customisation_product_future.result()
        if success:
            customisations.append(customisation)
            products_to_resume.append(product)
        else:
            products_to_repeat.append(product)

    if len(customisations) > 0:

        add_func = GetCustomisation(customisations)

        concurrent_download(
            products_to_resume,
            order,
            output_dir,
            token,
            customization_add_func=add_func,
            tailor_download_func=tailor_download,
        )
    if len(products_to_repeat) > 0:
        concurrent_download(
            products_to_repeat,
            order,
            output_dir,
            token,
            customization_add_func=lambda x: datatailor.new_customisation(x, chain),
            tailor_download_func=tailor_download,
        )


class GetCustomisation:
    def __init__(self, customisations: List[Customisation]):
        self.cnt = 0
        self.customisations = customisations

    def __call__(self, _product: Product) -> Customisation:
        result = self.customisations[self.cnt]
        if self.cnt < len(self.customisations):
            self.cnt += 1
        return result


def status(order: Order) -> None:
    order_dict = order.deserialize()

    pid_max_len = len(max(order_dict["products_to_process"].keys(), key=len))
    for p_id, p_info in order_dict["products_to_process"].items():
        p_id_str = f"{p_id}".ljust(pid_max_len)
        print(f"{p_id_str}:\t{p_info['server_state']}")


State = namedtuple("State", "name log")


class WaitForSuccess:
    def __init__(
        self,
        order: Order,
        timeout: float = 600,
        polling_interval: float = 1.0,
    ):
        super().__init__()
        logger.debug(f"New WaitForSuccess {repr(self)}")

        self.state = State("QUEUED", "")
        self.abort = False
        self.terminated = False
        self.failed = False
        self._state_transitions: Dict[str, List[str]] = {
            "QUEUED": ["QUEUED", "RUNNING", "DONE", "FAILED"],
            "RUNNING": ["RUNNING", "DONE", "FAILED"],
            "DONE": [],
        }
        self.timeout = timeout
        self.timed_out = False
        self.polling_interval = polling_interval
        self.order = order

    def __str__(self) -> str:
        return f"{str(self.customisationproduct)}"

    def run(self, customisationproduct: CustomisationProduct) -> None:
        self.state_timer = self.windup_timer()
        self.customisationproduct = customisationproduct
        while not (self.terminated or self.abort):
            self.step()
            if self.timed_out:
                logger.error(f"{self} timed_out")
                raise CustomisationTimeoutError(
                    f"{self.customisationproduct.customisation._id} timed out"
                )
        if self.state_timer:
            self.state_timer.cancel()

    def pre_run(
        self,
        product: Product,
        customisation_add_func: Callable[[Product], Customisation],
        max_retries: int,
    ) -> CustomisationProduct:
        customisation = add_customisation(
            product,
            order=self.order,
            add_func=customisation_add_func,
            max_retries=max_retries,
        )
        return CustomisationProduct(customisation, product)

    def terminate(self) -> None:
        self.abort = True
        self.state.name == "FAILED"
        self.failed = True

    def step(self) -> None:
        try:
            if self.state.name in ["QUEUED", "RUNNING"] and not self.abort:
                self.transition(self.customisationproduct.customisation.status)
                return

            self.terminated = self.state.name == "DONE"
            self.failed = self.state.name == "FAILED" or self.abort
            if self.terminated:
                if self.state_timer:
                    self.state_timer.cancel()
                return
            if self.failed or self.abort:
                if self.state_timer:
                    self.state_timer.cancel()
                raise FailedStateTransitionError(
                    f"Server state is: {self.state.name}", faillog=self.get_latest_log()
                )

            if self.state.name not in self._state_transitions.keys():
                self.state_timer.cancel()
                raise InvalidStateTransitionError(
                    "Unexpected State: {self.state.name})",
                    old_state=self.state,
                    new_state=State(self.state.name, self.get_latest_log()),
                )
        except TypeError as te:
            print(traceback.format_exc())

    def transition(self, new_state: str, extra_info: Optional[Dict[str, Any]] = {}) -> None:
        if self.state.name != new_state:
            logger.info(f"{self}: State change: {self.state.name} -> {new_state}")
        if new_state not in self._state_transitions[self.state.name]:
            self.state_timer.cancel()
            raise InvalidStateTransitionError(
                f"Tried to transition from state {self.state} to {new_state}, "
                "which is not expected",
                old_state=self.state,
                new_state=State(new_state, self.get_latest_log()),
            )
        elif self.state.name != new_state:
            self.state_timer.cancel()
            self.state_timer = self.windup_timer()
            self.state = State(new_state, self.get_latest_log())
            if self.order:
                self.order.update(
                    self.customisationproduct.customisation._id,
                    self.customisationproduct.product._id,
                    self.state.name,
                )

    def windup_timer(self) -> threading.Timer:
        logger.debug(f"{repr(self)} windup_timer")
        timer = threading.Timer(self.timeout, self.on_timeout)
        timer.start()
        return timer

    def on_timeout(self) -> None:
        logger.debug(f"{repr(self)} on_timeout")
        self.timed_out = True

    def get_latest_log(self) -> str:
        try:
            return self.customisationproduct.customisation.logfile
        except UnableToGetCustomisationError:
            return "Unable to get logs"


def wait_for_done_customisation(
    wait_for_success: WaitForSuccess,
    product: Product,
    customization_add_func: Callable[[Product], Customisation],
    max_retries: int = 10,
    max_timeouts: int = 3,
) -> Optional[CustomisationProduct]:
    retries = max_retries
    timeouts = max_timeouts

    result = wait_for_success.pre_run(product, customization_add_func, max_retries)
    if result.customisation:
        while retries > 0:
            try:
                wait_for_success.run(result)
                return result
            except FailedStateTransitionError as fste:
                check_invalid_state_transition_changelog(fste)
                retries -= 1
                continue
            except CustomisationTimeoutError as cte:
                retries -= 1
                timeouts -= 1
                if timeouts < 1:
                    raise FatalEumdacError(EumdacError(f"{cte}"))

                continue
    else:
        logger.error(f"Could not create customisation for {product}")
    return None


class InvalidStateTransitionError(Exception):
    def __init__(self, msg: str, old_state: State, new_state: State):
        self.old_state = old_state
        self.new_state = new_state
        super().__init__(msg)


class CustomisationTimeoutError(Exception):
    pass


def download(datastore: DataStore, products: Iterable[Product], output_dir: Path) -> None:
    for product in products:
        for entry in product.entries:
            download_product(product, entry, output_dir)


def download_product(product: Product, entry: str, output_dir: Path) -> None:
    with product.open(entry=entry) as fsrc:
        output = output_dir / fsrc.name
        if output.is_file():
            print(f"Skip {fsrc.name} it already exists")
        else:
            print(f"Downloading {fsrc.name}")
            tmp = output_dir / (fsrc.name + ".tmp")
            with tmp.open(mode="wb") as fdst:
                # note: currently, there is no content-length header
                # in the data store http response, so it is not simple to
                # build a progress bar. In case it is added in future,
                # just check fsrc.getheader("Content-Length")
                shutil.copyfileobj(fsrc, fdst)
            tmp.rename(output)


if __name__ == "__main__":
    main()
