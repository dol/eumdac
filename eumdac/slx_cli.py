"""slx_dt
Usage:
    slx_dt -c <collection_id> ((--time-range <start> <stop>) | (-p <product_id>)...) --output_dir=<out_dir> [--chain=<chain>] [--file-pattern=<filepattern>] ][--verbose]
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
from __future__ import annotations

import concurrent
import fnmatch
import os
import signal
import sys
import shutil
import tempfile
import threading
import time
import traceback
import typing

from collections import namedtuple
from concurrent.futures import Future
from datetime import timedelta
from pathlib import Path
from typing import *

import yaml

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
from eumdac.fake import FakeDataStore, FakeDataTailor  # type: ignore
from eumdac.product import Product
from eumdac.customisation import Customisation
from eumdac.datastore import DataStore
from eumdac.token import AccessToken
from eumdac.logging import logger


class FailedStateTransitionError(Exception):
    def __init__(self, msg: str, faillog: str) -> None:
        self.faillog = faillog
        super().__init__(msg)

    def find_lines(self, search_string: str) -> Generator[str, None, None]:
        if self.faillog:
            for l in self.faillog.splitlines():
                if search_string in l:
                    result_text = l.split(" - ")[-1]
                    yield result_text


class SlxFutureFunc:
    def __init__(self) -> None:
        self.aborted = False

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError()

    def abort(self) -> None:
        self.aborted = True


class SlxThreadPoolExecutor(concurrent.futures.ThreadPoolExecutor):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.functors: List[SlxFutureFunc] = []
        super().__init__(*args, **kwargs)

    def slx_shutdown(self) -> None:
        for f in self.functors:
            f.abort()
        return super().shutdown()

    def slx_submit(self, fn: SlxFutureFunc, *args: Any, **kwargs: Any) -> Future[Any]:
        self.functors.append(fn)
        return super().submit(fn, *args, **kwargs)


class AngrySigIntHandler:
    def __init__(self, max_block: int = 3) -> None:
        self.max_block = max_block
        self.ints_received = 0

    def __call__(self, *args: Any) -> None:
        self.ints_received += 1
        if self.ints_received > self.max_block:
            logger.warning("Forced shut down.")
            sys.exit(1)
        logger.warning(
            "Currently shutting down. "
            f"Interrupt {self.max_block - self.ints_received + 1} "
            "more times to forcefully shutdown."
        )


def resolve_order(order_name: str) -> Order:
    if order_name == "latest":
        filenames = list(all_order_filenames())
        if len(filenames) == 0:
            logger.error("No order files found. Cannot use 'latest'")
            sys.exit(1)
        return Order(latest_order_file())
    return Order(get_order_dir() / Path(f"{order_name}.yml"))


class SlxDtApp:
    def __init__(
        self,
        datastore: Any,
        datatailor: Any,
        args: Any,
    ) -> None:
        # TODO: use information from Order
        self.server_state_monitor_executor = SlxThreadPoolExecutor(max_workers=3)
        self.download_executor = SlxThreadPoolExecutor(max_workers=2)
        self.datastore = datastore
        self.datatailor = datatailor
        self.args = args

    def run(self) -> int:
        try:
            return self._run_app()
        except FatalEumdacError as fee:
            logger.error(f"Fatal error during execution: {fee}")
            self.order.remote_delete_failed(self.datatailor)
            return 1

    def _run_app(self) -> int:
        logger.info("Starting eumdac")
        if self.args["list-orders"]:
            filenames = list(all_order_filenames())
            logger.info(f"Found {len(filenames)} order(s)")
            for filename in filenames:
                logger.info(f"\t{filename.stem}")
            return 0

        if self.args["status"]:
            order_name = self.args["<order_name>"]
            self.order = resolve_order(order_name)
            status(self.order)
            return 0

        if self.args["--output_dir"]:
            output_dir = Path(self.args["--output_dir"])
            output_dir.mkdir(exist_ok=True, parents=True)

        if self.args["resume"]:
            order_name = self.args["<order_name>"]
            self.order = resolve_order(order_name)
            order_type = self.order.deserialize()["type"]
            if order_type == "tailor":
                self.tailor_resume()
            elif order_type == "download":
                self.download_order()
            else:
                logger.error(f"Unknown order type: {self.order.deserialize()['type']}")
            return 0
        if self.args["repeat"]:
            order_name = self.args["<order_name>"]
            self.order = resolve_order(order_name)
            order_type = self.order.deserialize()["type"]
            if order_type == "tailor":
                self.tailor_repeat()
            elif order_type == "download":
                self.download_order()
            else:
                logger.error(f"Unknown order type: {self.order.deserialize()['type']}")
            return 0

        collection_id = self.args["--collection"]
        product_ids = self.args["--product"]
        start = self.args["<start>"]
        stop = self.args["<stop>"]

        collection = self.datastore.get_collection(collection_id)

        products: Iterable[Product] = []
        if all((start, stop)):
            try:
                products = collection.search(dtstart=start, dtend=stop)
            except TypeError:
                logger.error("Please provide valid start and stop time")
                return 1
        else:
            products = [self.datastore.get_product(collection_id, p_id) for p_id in product_ids]

        order_fn = new_order_filename()
        if self.args["--chain"]:
            chain_p = Path(self.args["--chain"])
            with chain_p.open("r", encoding="utf8") as file:
                chain = yaml.safe_load(file)
            chain = Chain(**chain)

            self.order = Order(order_fn)
            self.order.initialize(chain, products, output_dir, self.args["--file-pattern"])
            self.concurrent_tailor_download(
                products,
                output_dir,
                customization_add_func=lambda x: self.datatailor.new_customisation(x, chain),
            )
            return 0

        # plain download
        self.order = Order(order_fn)
        self.order.initialize(None, products, output_dir, self.args["--file-pattern"])
        self.download_order()
        return 0

    def shutdown(self) -> None:
        self.server_state_monitor_executor.slx_shutdown()
        self.download_executor.slx_shutdown()

    def concurrent_tailor_download(
        self,
        products: Iterable[Product],
        output_dir: Path,
        customization_add_func: Callable[[Product], Customisation],
        timeout: float = 600,
    ) -> None:
        customisation_futures: List[Future[Any]] = []
        download_futures = []

        failed_customisations = []
        done_customistations = []
        for product in products:
            customisation_futures.append(
                self.server_state_monitor_executor.slx_submit(
                    WaitForDoneCustomisationFutureFunc(customization_add_func, self.order),
                    product,
                )
            )

        while customisation_futures:
            done_concurrent_futures: List[Future[Any]] = []
            not_done_concurrent_futures: List[Future[Any]] = customisation_futures
            try:
                (done_concurrent_futures, not_done_concurrent_futures,) = [
                    list(x)
                    for x in concurrent.futures.wait(
                        customisation_futures,
                        return_when=concurrent.futures.FIRST_COMPLETED,
                        timeout=None,
                    )
                ]
                for future in done_concurrent_futures:
                    customisation_futures.remove(future)
            except concurrent.futures.TimeoutError:
                # TODO: handle global timeout for all customisations
                pass

            # at this point done_concurrent_futures contain all finished customisations
            # now check if they failed and submit a task to download the result if success
            for done_future in done_concurrent_futures:
                try:
                    completed_customistation = done_future.result()
                    done_customistations.append(completed_customistation)
                except FatalEumdacError as fatal_eumdac_error:
                    for future in customisation_futures:
                        future.cancel()
                    self.server_state_monitor_executor.slx_shutdown()
                    if fatal_eumdac_error.extra_info:
                        logger.error(
                            f"Fatal error: {fatal_eumdac_error} - {fatal_eumdac_error.extra_info['title']}: {fatal_eumdac_error.extra_info['description']}"
                        )
                    else:
                        logger.error(f"Fatal error: {fatal_eumdac_error}")
                    raise
                except CustomisationTimeoutError as te:
                    logger.error(f"{completed_customistation} timed out: {te}")
                    failed_customisations.append(completed_customistation)
                    continue
                except Exception as exc:
                    logger.error(f"{done_future} failed: {exc}")
                    failed_customisations.append(done_future)
                    continue

                if completed_customistation:
                    logger.debug(f"{completed_customistation} processed and ready to download.")
                    download_futures.append(
                        self.download_executor.slx_submit(
                            DownloadRunFutureFunc(self.order, output_dir),
                            completed_customistation,
                            product._id,
                        )
                    )
                else:
                    logger.warning(f"Serverside failure. Maximum retries reached. Aborting.")
        _ = concurrent.futures.wait(download_futures, return_when=concurrent.futures.ALL_COMPLETED)

    def tailor_repeat(self, output_dir: Optional[Path] = None) -> None:
        """trigger the repetition of the given order"""
        order_dict = self.order.deserialize()
        if not output_dir:
            output_dir = Path(order_dict["output_dir"])

        chain = Chain(**order_dict["chain"])
        products = []
        for p_id, p_info in order_dict["products_to_process"].items():
            products.append(self.datastore.get_product(p_info["col_id"], p_id))

        self.concurrent_tailor_download(
            products,
            output_dir,
            customization_add_func=lambda x: self.datatailor.new_customisation(x, chain),
        )

    def tailor_resume(self, output_dir_arg: Optional[Path] = None) -> None:
        order_dict = self.order.deserialize()
        if not output_dir_arg:
            output_dir = order_dict["output_dir"]
        else:
            output_dir = output_dir_arg

        chain = Chain(**order_dict["chain"])

        # handle existing customisations
        customisations = []
        products_to_resume = []
        products_to_repeat = []

        # query all customisation states
        success_customisation_product_futures = []
        for p_id, p_info in order_dict["products_to_process"].items():
            success_customisation_product_futures.append(
                self.server_state_monitor_executor.slx_submit(
                    StateQueryFutureFunc(), p_id, p_info, self.datatailor, self.datastore
                )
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

        if len(products_to_resume) > 0:
            self.concurrent_tailor_download(
                products_to_resume,
                output_dir,
                customization_add_func=GetCustomisation(customisations),
            )
        if len(products_to_repeat) > 0:
            self.concurrent_tailor_download(
                products_to_repeat,
                output_dir,
                customization_add_func=lambda x: self.datatailor.new_customisation(x, chain),
            )

    def download_order(self) -> None:
        order_dict = self.order.deserialize()
        product_ids = order_dict["products_to_process"].keys()
        file_patterns = order_dict["file_patterns"]
        output_dir = Path(order_dict["output_dir"])

        for product_id in product_ids:
            col_id = order_dict["products_to_process"][product_id]["col_id"]
            product = self.datastore.get_product(col_id, product_id)
            if file_patterns:
                entries = product.entries
                filtered_entries = []
                for pattern in file_patterns:
                    matches = fnmatch.filter(entries, pattern)
                    filtered_entries.extend(matches)
                entries = filtered_entries
                for entry in entries:
                    self.download_product(product, entry, output_dir)
            else:
                self.download_product(product, None, output_dir)

    @staticmethod
    def download_product(product: Product, entry: Optional[str], output_dir: Path) -> None:
        logger.info(f"Output directory: {os.path.abspath(output_dir)}")
        with product.open(entry=entry) as fsrc:
            output = output_dir / fsrc.name
            if entry:
                # when entry is used we create a subdirectory
                # to avoid overwriting common files
                output_subdir = output_dir / f"{product}"
                output_subdir.mkdir(exist_ok=True)
                output = output_subdir / fsrc.name

            if output.is_file():
                logger.info(f"Skip {output} it already exists")
            else:
                logger.info(f"Downloading {output}")
                tmp = Path(output.stem + ".tmp")
                with tmp.open(mode="wb") as fdst:
                    # note: currently, there is no content-length header
                    # in the data store http response, so it is not simple to
                    # build a progress bar. In case it is added in future,
                    # just check fsrc.getheader("Content-Length")
                    shutil.copyfileobj(fsrc, fdst)
                tmp.rename(output)


class DownloadRunFutureFunc(SlxFutureFunc):
    def __init__(self, order: Order, output_dir: Path):
        super().__init__()
        self.order = order
        self.output_dir = output_dir

    @typing.no_type_check
    def __call__(
        self,
        customisation: Customisation,
        product_id: str,
    ) -> None:
        results = customisation.outputs
        # compare with file_patterns from order_file
        file_patterns = self.order.deserialize()["file_patterns"]
        if file_patterns:
            filtered_results = []
            for pattern in file_patterns:
                matches = fnmatch.filter(results, pattern)
                filtered_results.extend(matches)
            results = filtered_results

        logger.debug(f"Starting download(s) for {results}")
        download_states = {result: "PENDING" for result in results}
        self.order.update(
            customisation._id,
            product_id,
            status=None,
            download_states=download_states,
        )

        for result in results:
            if self.aborted:
                break
            download_states[result] = "DOWNLOAD_ERROR"
            try:
                product_path = os.path.join(self.output_dir, os.path.basename(result))
                if os.path.isfile(product_path):
                    logger.info(f"Skipping download. File exists: {product_path}")
                    download_states[result] = "DOWNLOADED"
                else:
                    logger.info(f"Downloading output of job {customisation._id} for {product_id}")
                    with tempfile.TemporaryFile() as prod_tmp_obj:
                        with customisation.stream_output_iter_content(result) as chunks:
                            for chunk in chunks:
                                if self.aborted:
                                    break
                                prod_tmp_obj.write(chunk)
                            with open(product_path, "wb") as prod_obj:
                                shutil.copyfileobj(prod_tmp_obj, prod_obj)
                            logger.info(f"{os.path.basename(result)} has been downloaded.")
                            download_states[result] = "DOWNLOADED"
            except Exception as exc:
                logger.error(f"Error while downloading: {exc}")

            self.order.update(
                customisation._id,
                product_id,
                status=None,
                download_states=download_states,
            )

        # delete serverside customisation on success
        if "DOWNLOAD_ERROR" not in download_states.values():
            logger.info(f"Deleting customization {customisation._id} for {product_id}")
            customisation.delete()
        else:
            logger.warning(f"{customisation} download failed. Keeping customisation.")

    fatal_error_logs = {
        "ERROR": ["invalid", "INTERNAL ERROR"],
    }


def check_invalid_state_transition_changelog(error: FailedStateTransitionError) -> None:
    fatal_error_logs = {
        "ERROR": ["invalid", "INTERNAL ERROR"],
    }
    # find messages containing errors
    for severity, filters in fatal_error_logs.items():
        for line in error.find_lines(severity):
            if any(filter in line for filter in filters):
                desc = {"status": 200, "title": severity, "description": line}
                raise FatalEumdacError(EumdacError(line, desc))


class StateQueryFutureFunc(SlxFutureFunc):
    @typing.no_type_check
    def __call__(
        self, p_id: str, p_info: Dict[str, Any], datatailor: DataTailor, datastore: DataStore
    ) -> Tuple[bool, Optional[Customisation], Optional[Product]]:
        if self.aborted:
            return False, None, None
        product = datastore.get_product(p_info["col_id"], p_id)
        customisation_id = p_info["customisation"]
        if customisation_id is None:
            return False, None, product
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


class GetCustomisation:
    def __init__(self, customisations: List[Customisation]):
        self.cnt = 0
        self.customisations = customisations
        self.lock = threading.Lock()

    def __call__(self, _product: Product) -> Customisation:
        with self.lock:
            result = self.customisations[self.cnt]
            if self.cnt < len(self.customisations):
                self.cnt += 1
            return result


def status(order: Order) -> None:
    order_dict = order.deserialize()

    pid_max_len = len(max(order_dict["products_to_process"].keys(), key=len))
    for p_id, p_info in order_dict["products_to_process"].items():
        p_id_str = f"{p_id}".ljust(pid_max_len)
        logger.info(f"{p_id_str}:\t{p_info['server_state']}")


State = namedtuple("State", "name log")


class WaitForDoneCustomisationFutureFunc(SlxFutureFunc):
    def __init__(
        self,
        customization_add_func: Callable[[Product], Customisation],
        order: Order,
        timeout: float = 600,
        polling_interval: float = 1.0,
        max_retries: int = 10,
        max_timeouts: int = 3,
        wait_timedelta: timedelta = timedelta(seconds=5.0),
    ) -> None:
        super().__init__()
        self.customization_add_func = customization_add_func
        self.order = order
        self.timeout = timeout
        self.polling_interval = polling_interval
        self.max_retries = max_retries
        self.max_timeouts = max_timeouts
        self.wait_timedelta = wait_timedelta

        self.terminated = False
        self.failed = False
        self.state = State("UNSUBMITTED", "")
        self.state_transitions: Dict[str, List[str]] = {
            "UNSUBMITTED": ["QUEUED", "RUNNING", "DONE", "FAILED", "INACTIVE"],
            "QUEUED": ["QUEUED", "RUNNING", "DONE", "FAILED", "INACTIVE"],
            "RUNNING": ["RUNNING", "DONE", "FAILED", "INACTIVE"],
            "DONE": [],
            "FAILED": [],
            "INACTIVE": [],
        }
        self.timed_out = False

    @typing.no_type_check
    def __call__(
        self,
        product: Product,
    ) -> Optional[Customisation]:
        customisation = self.try_to_add_customisation(product)
        if customisation:
            return self.wait_for_success(customisation, product)
        else:
            return None

    def try_to_add_customisation(self, product: Product) -> Optional[Customisation]:
        retries = 0
        while True:
            if self.aborted:
                return None

            if retries >= self.max_retries:
                raise CustomisationError(f"Could not add customisation after {retries} retries")
            try:
                return self.customization_add_func(product)
            except EumdacError as e:
                retries += 1
                try:
                    check_error_response(e)
                except ExceedingNumberOfCustomisationsEumdacError as exceeding_number_error:
                    self.order.set_num_workers(exceeding_number_error.number_of_customisations)

                logger.warning(f"{e}: Could not create customisation. Retry: {retries}")
                time.sleep(self.wait_timedelta.total_seconds())

    def wait_for_success(self, customisation: Customisation, product: Product) -> Customisation:
        retries = 0
        timeouts = 0
        while retries < self.max_retries:
            if self.aborted:
                break
            self.state_timer = self.windup_timer()
            try:
                while not self.aborted and not self.terminated:
                    self.step(customisation, product._id)
                    if self.timed_out:
                        logger.error(f"{self} timed_out")
                        retries += 1
                        timeouts += 1
                        if timeouts >= self.max_timeouts:
                            raise FatalEumdacError(EumdacError(f"{customisation._id} timed out"))
                break
            except FailedStateTransitionError as fste:
                check_invalid_state_transition_changelog(fste)

                if customisation:
                    if self.state.name == "INACTIVE":
                        customisation.kill()
                    customisation.delete()

                retries += 1
                logger.debug(f"{self} failed with {fste} on try {retries}/{self.max_retries}")
                if retries < self.max_retries:
                    # if we retry this reinitialize state
                    self.state = State("UNSUBMITTED", "")

                while retries < self.max_retries:
                    ret_customisation = self.try_to_add_customisation(product)
                    if ret_customisation:
                        customisation = ret_customisation
                        break
                    retries += 1

            finally:
                self.state_timer.cancel()
                if retries >= self.max_retries:
                    raise FatalEumdacError(EumdacError(f"{customisation._id} is inactive"))

        return customisation

    def step(self, customisation: Customisation, product_id: str) -> None:
        self.transition(customisation, product_id)

        self.terminated = self.state.name == "DONE"
        self.failed = self.state.name in ["FAILED", "INACTIVE"]
        if self.terminated:
            return
        if self.failed:
            raise FailedStateTransitionError(
                f"Server state is: {self.state.name}",
                faillog=self.get_latest_log(customisation),
            )

        if self.state.name not in self.state_transitions.keys():
            raise InvalidStateTransitionError(
                "Unexpected State: {self.state.name})",
                old_state=self.state,
                new_state=State(self.state.name, self.get_latest_log(customisation)),
            )

    def transition(
        self,
        customisation: Customisation,
        product_id: str,
        extra_info: Optional[Dict[str, Any]] = {},
    ) -> None:
        new_state = customisation.status
        if self.state.name != new_state:
            logger.debug(f"{customisation}: State change: {self.state.name} -> {new_state}")
            notify_user(product_id, customisation._id, new_state)
        if new_state not in self.state_transitions[self.state.name]:
            self.state_timer.cancel()
            raise InvalidStateTransitionError(
                f"Tried to transition from state {self.state} to {new_state}, "
                "which is not expected",
                old_state=self.state,
                new_state=State(new_state, self.get_latest_log(customisation)),
            )
        elif self.state.name != new_state:
            self.state_timer.cancel()
            self.state_timer = self.windup_timer()
            self.state = State(new_state, self.get_latest_log(customisation))
            if self.order:
                self.order.update(
                    customisation._id,
                    product_id,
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

    def get_latest_log(self, customisation: Customisation) -> str:
        try:
            return customisation.logfile
        except UnableToGetCustomisationError:
            return "Unable to get logs"


class InvalidStateTransitionError(Exception):
    def __init__(self, msg: str, old_state: State, new_state: State) -> None:
        self.old_state = old_state
        self.new_state = new_state
        super().__init__(msg)


class CustomisationTimeoutError(Exception):
    pass


def notify_user(product_id: str, customisation_id: str, state: str) -> None:
    suffix = {
        "QUEUED": "is now queued",
        "RUNNING": "is now running",
        "DONE": "has finished",
        "FAILED": "has failed",
        "INACTIVE": "is inactive",
    }
    logger.info(f"Job {customisation_id} for {product_id} {suffix[state]}")
