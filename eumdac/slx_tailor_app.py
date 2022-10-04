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
import shutil
import tempfile
import threading
import time
import typing

from collections import namedtuple
from concurrent.futures import Future
from datetime import timedelta
from pathlib import Path
from typing import *

from eumdac.customisation import Customisation
from eumdac.datastore import DataStore
from eumdac.datatailor import DataTailor
from eumdac.errors import (
    EumdacError,
    FatalEumdacError,
    ExceedingNumberOfCustomisationsEumdacError,
    CustomisationError,
    UnableToGetCustomisationError,
)
from eumdac.errors import check_error_response
from eumdac.fake import FakeDataStore, FakeDataTailor  # type: ignore
from eumdac.job_id import JobIdentifactor
from eumdac.logging import logger
from eumdac.order import (
    Order,
)
from eumdac.product import Product
from eumdac.tailor_models import Chain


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


class SlxTailorApp:
    def __init__(
        self,
        order: Order,
        datastore: Any,
        datatailor: Any,
    ) -> None:
        self.server_state_monitor_executor = SlxThreadPoolExecutor(max_workers=3)
        self.download_executor = SlxThreadPoolExecutor(max_workers=2)
        self.datastore = datastore
        self.datatailor = datatailor
        self.order = order

        with self.order.dict_from_file() as order_d:
            self.output_dir = Path(order_d["output_dir"])
            self.output_dir.mkdir(exist_ok=True, parents=True)
            self.chain = Chain(**order_d["chain"])

    def run(self) -> None:
        try:
            return self.resume()
        except FatalEumdacError as fee:
            logger.error(f"Fatal error during execution: {fee}")
            self.order.remote_delete_failed(self.datatailor)

    def shutdown(self) -> None:
        self.server_state_monitor_executor.slx_shutdown()
        self.download_executor.slx_shutdown()

    def concurrent_download(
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

        num_jobs = len(list(self.order.iter_product_info()))
        job_identificator = JobIdentifactor(num_jobs)

        for product in products:
            customisation_futures.append(
                self.server_state_monitor_executor.slx_submit(
                    WaitForDoneCustomisationFutureFunc(
                        customization_add_func, self.order, job_identificator
                    ),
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
                pass

            # at this point done_concurrent_futures contain all finished customisations
            # now check if they failed and submit a task to download the result if success
            for done_future in done_concurrent_futures:
                try:
                    completed_customistation, product = done_future.result()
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
                            DownloadRunFutureFunc(
                                self.order,
                                output_dir,
                                job_identificator.job_id_str(product),
                            ),
                            completed_customistation,
                            product,
                        )
                    )
                else:
                    logger.warning(f"Serverside failure. Maximum retries reached. Aborting.")
        _ = concurrent.futures.wait(download_futures, return_when=concurrent.futures.ALL_COMPLETED)

    def resume(self) -> None:
        # handle existing customisations
        customisations = []
        products_to_resume = []
        products_to_repeat = []

        # query all customisation states
        success_customisation_product_futures = []

        for p_info in self.order.iter_product_info():
            success_customisation_product_futures.append(
                self.server_state_monitor_executor.slx_submit(
                    StateQueryFutureFunc(),
                    p_info.p_id,
                    p_info.p_dict,
                    self.datatailor,
                    self.datastore,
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
            self.concurrent_download(
                products_to_resume,
                self.output_dir,
                customization_add_func=GetCustomisation(customisations),
            )
        if len(products_to_repeat) > 0:
            self.concurrent_download(
                products_to_repeat,
                self.output_dir,
                customization_add_func=lambda x: self.datatailor.new_customisation(x, self.chain),
            )


class DownloadRunFutureFunc(SlxFutureFunc):
    def __init__(self, order: Order, output_dir: Path, job_id: str):
        super().__init__()
        self.order = order
        self.output_dir = output_dir
        self.job_id = job_id

    @typing.no_type_check
    def __call__(
        self,
        customisation: Customisation,
        product: Product,
    ) -> None:
        results = customisation.outputs
        # compare with file_patterns from order_file
        (file_patterns,) = self.order.get_dict_entries("file_patterns")
        if file_patterns:
            filtered_results = []
            for pattern in file_patterns:
                matches = fnmatch.filter(results, pattern)
                filtered_results.extend(matches)
            results = filtered_results

        logger.debug(f"{self.job_id} Starting download(s) for {results}")
        download_states = {result: "PENDING" for result in results}
        self.order.update(
            customisation._id,
            product._id,
            status=None,
            download_states=download_states,
        )

        num_total, num = self.order.resolve_product_num(product._id)
        for result in results:
            if self.aborted:
                break
            download_states[result] = "DOWNLOAD_ERROR"
            try:
                product_path = os.path.join(self.output_dir, os.path.basename(result))
                if os.path.isfile(product_path):
                    logger.info(f"{self.job_id} Skipping download. File exists: {product_path}")
                    download_states[result] = "DOWNLOADED"
                else:
                    logger.info(
                        f"{self.job_id} Downloading output of job {customisation._id} for {product._id}"
                    )
                    with tempfile.TemporaryFile() as prod_tmp_obj:
                        with customisation.stream_output_iter_content(result) as chunks:
                            for chunk in chunks:
                                if self.aborted:
                                    break
                                prod_tmp_obj.write(chunk)
                            with open(product_path, "wb") as prod_obj:
                                shutil.copyfileobj(prod_tmp_obj, prod_obj)
                            logger.info(
                                f"{self.job_id} {os.path.basename(result)} has been downloaded."
                            )
                            download_states[result] = "DOWNLOADED"
            except Exception as exc:
                logger.error(f"{self.job_id} Error while downloading: {exc}")

            self.order.update(
                customisation._id,
                product._id,
                status=None,
                download_states=download_states,
            )

        # delete serverside customisation on success
        if "DOWNLOAD_ERROR" not in download_states.values():
            logger.info(
                f"{self.job_id} Deleting customization {customisation._id} for {product._id}"
            )
            customisation.delete()
        else:
            logger.warning(f"{self.job_id} {customisation} download failed. Keeping customisation.")

    fatal_error_logs = {
        "ERROR": ["invalid", "INTERNAL ERROR"],
    }


def check_invalid_state_transition_changelog(error: FailedStateTransitionError) -> None:
    fatal_error_logs = {
        "ERROR": ["invalid", "INTERNAL ERROR", "incompatible"],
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
            download_states = p_info["download_states"]
            if "DOWNLOADED" in download_states.values():
                logger.warning(f"Customisation {customisation_id} has already been finished and downloaded.")
            else:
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


State = namedtuple("State", "name log")


class WaitForDoneCustomisationFutureFunc(SlxFutureFunc):
    def __init__(
        self,
        customization_add_func: Callable[[Product], Customisation],
        order: Order,
        job_identificator: JobIdentifactor,
        timeout: float = 600,
        polling_interval: float = 1.0,
        max_retries: int = 10,
        max_timeouts: int = 3,
        wait_timedelta: timedelta = timedelta(seconds=5.0),
    ) -> None:
        super().__init__()
        self.customization_add_func = customization_add_func
        self.order = order
        self.job_identificator = job_identificator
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
        self.job_identificator = job_identificator
        self.job_id = "(? / ?)"

    @typing.no_type_check
    def __call__(
        self,
        product: Product,
    ) -> Optional[Customisation]:
        # Set the job id only when the Future is actually called by the Scheduler to ensure
        # (somwhat) correct ordering.
        self.job_identificator.register(product)
        self.job_id = self.job_identificator.job_id_str(product)
        logger.info(
            f"Job {self.job_identificator.registered_objects[product]} of "
            f"{self.job_identificator.total_jobs} starting."
        )
        customisation = self.try_to_add_customisation(product)
        if customisation:
            return self.wait_for_success(customisation, product)
        else:
            # TODO this seems ugly
            return None, product

    def try_to_add_customisation(self, product: Product) -> Optional[Customisation]:
        retries = 0
        while True:
            if self.aborted:
                # TODO: returning None here looks wrong
                return None

            if retries >= self.max_retries:
                raise CustomisationError(
                    f"{self.job_id} Could not add customisation after {retries} retries"
                )
            try:
                return self.customization_add_func(product)
            except EumdacError as e:
                retries += 1
                try:
                    check_error_response(e)
                except ExceedingNumberOfCustomisationsEumdacError as exceeding_number_error:
                    self.order.set_num_workers(exceeding_number_error.number_of_customisations)

                logger.warning(
                    f"{self.job_id} {e}: Could not create customisation. Retry: {retries}"
                )
                time.sleep(self.wait_timedelta.total_seconds())

    def wait_for_success(
        self, customisation: Customisation, product: Product
    ) -> Tuple[Customisation, Product]:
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
                        logger.error(f"{self.job_id} {self} timed_out")
                        retries += 1
                        timeouts += 1
                        if timeouts >= self.max_timeouts:
                            raise FatalEumdacError(
                                EumdacError(f"{self.job_id} {customisation._id} timed out")
                            )
                break
            except FailedStateTransitionError as fste:
                check_invalid_state_transition_changelog(fste)

                if customisation:
                    if self.state.name == "INACTIVE":
                        customisation.kill()
                    customisation.delete()

                retries += 1
                logger.debug(
                    f"{self.job_id} {self} failed with {fste} on try {retries}/{self.max_retries}"
                )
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
                    raise FatalEumdacError(
                        EumdacError(f"{self.job_id} {customisation._id} is inactive")
                    )

        return customisation, product

    def step(self, customisation: Customisation, product_id: str) -> None:
        self.transition(customisation, product_id)

        self.terminated = self.state.name == "DONE"
        self.failed = self.state.name in ["FAILED", "INACTIVE"]
        if self.terminated:
            return
        if self.failed:
            raise FailedStateTransitionError(
                f"{self.job_id} Server state is: {self.state.name}",
                faillog=self.get_latest_log(customisation),
            )

        if self.state.name not in self.state_transitions.keys():
            raise InvalidStateTransitionError(
                "{self.job_id} Unexpected State: {self.state.name})",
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
            logger.debug(
                f"{self.job_id} {customisation}: State change: {self.state.name} -> {new_state}"
            )
            num_total, num = self.order.resolve_product_num(product_id)
            suffix = {
                "QUEUED": "is now queued",
                "RUNNING": "is now running",
                "DONE": "has finished",
                "FAILED": "has failed",
                "INACTIVE": "is inactive",
            }
            logger.info(
                f"{self.job_id} Customisation {customisation._id} for {product_id} {suffix[new_state]}"
            )
        if new_state not in self.state_transitions[self.state.name]:
            self.state_timer.cancel()
            raise InvalidStateTransitionError(
                f"{self.job_id} Tried to transition from state {self.state} to {new_state}, "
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
        logger.debug(f"{self.job_id} {repr(self)} windup_timer")
        timer = threading.Timer(self.timeout, self.on_timeout)
        timer.start()
        return timer

    def on_timeout(self) -> None:
        logger.debug(f"{self.job_id} {repr(self)} on_timeout")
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
