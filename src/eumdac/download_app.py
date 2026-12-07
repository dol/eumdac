"""module containing the DownloadApp which will be used when using
eumdac download **without** the --tailor argument."""

import concurrent
import concurrent.futures
import datetime
import fnmatch
import logging
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Generator, Mapping
from contextlib import ExitStack
from hashlib import md5, sha256
from pathlib import Path
from typing import Any, Protocol

import eumdac.product
from eumdac.config import config
from eumdac.errors import EumdacError
from eumdac.futures import (
    EumdacFutureFunc,
    EumdacThreadPoolExecutor,
    FutureAbortedError,
)
from eumdac.job_id import JobIdentifier
from eumdac.lockfile import try_open_locked
from eumdac.logging import EumdacLogger, logger
from eumdac.order import Order
from eumdac.product import Product
from eumdac.signals import signal_registry


def _divide_into_chunks(
    basedir: str, content_length: int, chunk_size: int
) -> Mapping[Path, tuple[int, int]]:
    """
    Divides a products content into chunks and returns a mapping of file paths to chunk ranges.

    Each chunk is represented by a tuple specifying the start and end byte positions within the file.
    The function creates new paths for each chunk, using the base directory and product name as
    part of the path, and appends the chunk index to the file name.

    Args:
        basedir (str): The base directory where chunks will be stored.
        prodname (str): The product name that will be used as a subdirectory or file prefix.
        content_length (int): The total size of the content (in bytes) to be divided.
        chunk_size (int): The size of each chunk in bytes.

    Returns:
        Mapping[Path, tuple[int, int]]: A dictionary where each key is a `Path` object pointing to
        a chunk file, and the value is a tuple indicating the start and end byte positions of the chunk.
        This is called chunk_dict in the code below.
    """
    ret = {
        Path(basedir) / f"chunk.{i}": (a, b)
        for i, (a, b) in enumerate(_chunk_ranges(content_length, chunk_size))
    }
    return ret


def _chunk_ranges(content_length: int, chunk_size: int) -> Generator[tuple[int, int], None, None]:
    cur = 0
    while True:
        if cur + chunk_size > content_length:
            break
        yield (cur, cur + chunk_size)
        cur += chunk_size
    if cur != content_length:
        yield (cur, content_length)


def _mb_per_s(bytes_downloaded: int, elapsed_time: float) -> float:
    """
    Calculate the download speed in MB/s.
    """
    if elapsed_time > 0:
        return (
            bytes_downloaded / 1024 / 1024
        ) / elapsed_time  # Convert bytes to MB, then calculate MB/s
    return 0.0


def log(level: int, message: str) -> None:
    if (
        sys.stdout.isatty()
        and logger._progress_handler
        and _download_speed_tracker.last_line_was_progress
    ):
        _download_speed_tracker.last_line_was_progress = False
        logger.log(level, "")
    logger.log(level, message)


class DownloadSpeedTracker:
    def __init__(self) -> None:
        self.total_bytes_downloaded = 0
        self.start_time = 0.0
        self.last_measured_speed = -1.0
        self.lock = threading.Lock()
        self.last_line_was_progress = False
        self.running = False

    def start(self) -> None:
        with self.lock:
            self.running = True
            self.start_time = time.time()
            self.last_update_time = self.start_time

    def stop(self) -> None:
        with self.lock:
            self.running = False

    def update(self, bytes_downloaded: int) -> None:
        if not self.running:
            return

        if self.start_time is None:
            raise RuntimeError("DownloadSpeedTracker has not been started. Call 'start()' first.")

        with self.lock:  # Ensure only one thread can update at a time
            self.total_bytes_downloaded += bytes_downloaded
            elapsed_time = time.time() - self.start_time
            mb_downloaded = self.total_bytes_downloaded / 1024 / 1024
            if elapsed_time > 0:
                self.last_measured_speed = mb_downloaded / elapsed_time

        self.last_line_was_progress = True
        logger.progress(
            f"Elapsed time: {datetime.timedelta(seconds=round(elapsed_time))!s}, {mb_downloaded} MB downloaded, current speed: {self.get_current_speed():.2f} MB/s"
        )

    def get_current_speed(self) -> float:
        if self.start_time is None:
            raise RuntimeError("DownloadSpeedTracker has not been started. Call 'start()' first.")

        with self.lock:  # Ensure consistent access to shared data
            return self.last_measured_speed


_download_speed_tracker = DownloadSpeedTracker()


class DownloadApp:
    def __init__(
        self,
        order: Order,
        datastore: Any,
        integrity: bool = False,
        download_threads: int = 3,
        chunk_size: int | None = None,
    ) -> None:
        self.download_executor = EumdacThreadPoolExecutor(
            name="download_executor", max_workers=download_threads
        )
        self.reassembling_executor = EumdacThreadPoolExecutor(
            name="reassembling_executor", max_workers=None
        )
        self.order = order
        self.datastore = datastore
        self.check_integrity = integrity
        num_jobs = len(list(self.order.iter_product_info()))
        self.job_identificator = JobIdentifier(num_jobs)
        self.num_download_threads = download_threads
        self.chunk_size = chunk_size

    def run(self) -> bool:
        log(EumdacLogger.LOGLEVEL_TRACE, "Starting download(s)")
        return self._run_app()

    def shutdown(self) -> None:
        # Wait for any in-flight order write to finish (issue #159), but do not
        # hold the lock while draining the pools: pool workers need it
        # (e.g. ReassembleChunkFunc calling order.update()), so holding it here
        # would deadlock and make the process unkillable.
        with self.order._lock:
            pass
        _download_speed_tracker.stop()
        self.reassembling_executor.pool_shutdown()
        self.download_executor.pool_shutdown()

    def _run_app(self) -> bool:
        with ExitStack() as locks:
            try:
                return self._run_app_locked(locks)
            except BaseException:
                self.shutdown()
                raise

    def _run_app_locked(self, locks: ExitStack) -> bool:
        with self.order.dict_from_file() as order_d:
            output_dir = order_d["output_dir"]
            output_dir = Path(output_dir).resolve()
            output_dir.mkdir(exist_ok=True, parents=True)
            dirs = order_d["dirs"]
            onedir = order_d["onedir"]

        (file_patterns,) = self.order.get_dict_entries("file_patterns")
        log(logging.INFO, f"Output directory: {output_dir}")

        success = True

        _download_speed_tracker.start()

        reassembling_futures = []
        tempdirs: set[Path] = set()

        def remove_tmp_dirs() -> None:
            log(
                EumdacLogger.LOGLEVEL_TRACE,
                f"remove_tmp_dirs called, {len(tempdirs)} dirs: {tempdirs}",
            )
            for tempdir in tempdirs:
                if tempdir.exists():
                    log(EumdacLogger.LOGLEVEL_TRACE, f"remove_tmp_dirs: removing {tempdir}")
                    shutil.rmtree(tempdir)

        signal_registry.register(signal.SIGINT, remove_tmp_dirs)
        locks.callback(signal_registry.unregister, signal.SIGINT, remove_tmp_dirs)

        for product in self.order.get_products(self.datastore):
            self.job_identificator.register(product)
            with self.order.dict_from_file() as order_d:
                state = order_d["products_to_process"][product._id]["server_state"]
            if state == "DONE":
                continue
            if file_patterns:
                entries = product.entries
                filtered_entries = []
                for pattern in file_patterns:
                    matches = fnmatch.filter(entries, pattern)
                    filtered_entries.extend(matches)
                entries = filtered_entries
            else:
                entries = [None]

            for entry in entries:
                download_futures = []
                job_id = self.job_identificator.job_id_tuple(product)
                try:
                    with product.open(entry=entry, chunk=(0, 1)) as fsrc:
                        fsrc_name = fsrc.name
                        content_size = _get_content_size(fsrc)
                except eumdac.product.ProductError as e:
                    logger.error(f"{_print_job_id_info(job_id)} Skipping download: {e}")
                    success = False
                    continue

                output = _compute_output_path(
                    product,
                    fsrc_name,
                    dirs,
                    onedir,
                    entry,
                    output_dir,
                )
                if content_size is None:
                    logger.error(
                        f"{_print_job_id_info(job_id)} Cannot download {output.name}: "
                        "the server did not provide a content length"
                    )
                    success = False
                    continue

                lock_name = sha256(output.name.encode("utf-8")).hexdigest()
                lock_path = output.parent / f".eumdac-{lock_name}.lock"
                if not locks.enter_context(try_open_locked(lock_path)):
                    logger.error(
                        f"{_print_job_id_info(job_id)} Download already in progress: {output}"
                    )
                    success = False
                    continue

                if _already_present(
                    product,
                    output,
                    job_id,
                    self.check_integrity,
                ):
                    continue
                funcs, chunk_dict = get_download_funcs(
                    product,
                    entry,
                    output,
                    content_size,
                    job_id,
                    self.num_download_threads,
                    self.chunk_size,
                )

                tempdirs.add(next(iter(chunk_dict.keys())).parent)
                locks.callback(
                    shutil.rmtree, next(iter(chunk_dict.keys())).parent, ignore_errors=True
                )

                for func, args in funcs:
                    f = self.download_executor.pool_submit(func, *args)
                    if f is not None:
                        download_futures.append(f)
                f = self.reassembling_executor.pool_submit(
                    ReassembleChunkFunc(),
                    download_futures,
                    chunk_dict,
                    product,
                    output,
                    self.check_integrity,
                    job_id,
                    self.order,
                )
                if f is not None:
                    reassembling_futures.append(f)

        # Allow interruptions to be processed while futures are running
        while True:
            if all(not x.running() for x in reassembling_futures):
                break
            time.sleep(0.1)
        # Finally process the outcome of all the completed futures
        for f in concurrent.futures.as_completed(reassembling_futures):
            success = success and f.result()

        return success


def get_download_funcs(
    product: Product,
    entry: str | None,
    output: Path,
    content_size: int | None,
    job_id: tuple[int, str],
    num_threads: int,
    chunk_size: int | None,
) -> tuple[list[Any], Mapping[Path, tuple[int, int] | None]]:
    if content_size is None:
        raise ValueError("Cannot download a product without a known content length")
    tempdir = tempfile.mkdtemp(dir=output.parent, prefix=".eumdac-", suffix=".tmp")
    chunk_dict: Mapping[Path, tuple[int, int] | None]
    if content_size is not None:
        if chunk_size is None:
            # At this point we know the content size and can do a chunk based download
            min_chunk_size = 1024 * 1024 * 100  # 100 MB
            chunk_size = max(content_size // (num_threads), min_chunk_size)

        chunk_dict = _divide_into_chunks(tempdir, content_size, chunk_size)

        log_str = (
            f"{_print_job_id_info(job_id)} Preparing download of {_print_product(product, output)}"
        )
        if len(chunk_dict) > 1:
            log_str = f"{log_str}, splitting in {len(chunk_dict)} chunks."
        log(logging.INFO, log_str)

        download_funcs = []
        chunk_range: tuple[int, int] | None
        for chunk_name, chunk_range in chunk_dict.items():
            if len(chunk_dict) == 1:
                chunk_range = None
            download_fname = chunk_name
            log(
                EumdacLogger.LOGLEVEL_TRACE,
                f"Scheduling DownloadChunkFunc fo {product}, with range {chunk_range} to {download_fname}",
            )
            download_funcs.append(
                (
                    DownloadChunkFunc(),
                    (job_id, product, entry, download_fname, chunk_range),
                )
            )
    return download_funcs, chunk_dict


class ReassembleChunkFunc(EumdacFutureFunc):
    def __call__(
        self,
        download_futures: list[concurrent.futures.Future],
        chunk_dict: Mapping[Path, tuple[int, int]],
        product: Product,
        output: Path,
        check_integrity: bool,
        job_id: tuple[int, str],
        order: Order,
    ) -> bool:
        success = False

        tempdir = next(iter(chunk_dict)).parent
        staged_output = tempdir / "assembled"
        try:
            while not all(future.done() for future in download_futures):
                if self.aborted:
                    raise FutureAbortedError()
                time.sleep(0.1)
            if any(future.cancelled() or future.exception() for future in download_futures):
                log(logging.ERROR, f"{_print_job_id_info(job_id)} A download chunk failed")
                success = False
            else:
                success = self._assemble_and_publish(
                    chunk_dict, product, output, staged_output, check_integrity, job_id
                )
        finally:
            shutil.rmtree(tempdir, ignore_errors=True)

        if success:
            order.update(None, product._id, "DONE")
            log(
                logging.INFO,
                f"{_print_job_id_info(job_id)} Download complete: {_print_product(product, output)}, current speed: {_download_speed_tracker.get_current_speed():.2f} MB/s",
            )
        else:
            order.update(None, product._id, "FAILED")
            log(
                logging.ERROR,
                f"{_print_job_id_info(job_id)} Download failure: {product}",
            )

        return success

    def _assemble_and_publish(
        self,
        chunk_dict: Mapping[Path, tuple[int, int]],
        product: Product,
        output: Path,
        staged_output: Path,
        check_integrity: bool,
        job_id: tuple[int, str],
    ) -> bool:
        if not _check_chunks(chunk_dict, _print_job_id_info(job_id)):
            # avoid reporting errors when the process is interrupted
            if not self.aborted:
                log(
                    logging.ERROR,
                    f"{_print_job_id_info(job_id)} Could not verify all chunks from {product}",
                )
            return False
        else:
            # reassemble the chunks into the outputfile
            _reassemble_from_chunks(chunk_dict, staged_output)

            if not check_integrity:
                success = True
            else:
                if product.md5 is None:
                    log(
                        logging.WARNING,
                        f"{_print_job_id_info(job_id)} Skipping integrity check: no MD5 metadata found for {_print_product(product, output)}",
                    )
                    success = True
                elif not _md5_check(staged_output, product.md5):
                    log(
                        logging.WARNING,
                        f"{_print_job_id_info(job_id)} Integrity check failed for {_print_product(product, output)} with MD5:  {product.md5}",
                    )
                    success = False
                else:
                    log(
                        logging.INFO,
                        f"{_print_job_id_info(job_id)} Integrity check successful for {_print_product(product, output)} with MD5: {product.md5}",
                    )
                    success = True

        if success:
            if self.aborted:
                raise FutureAbortedError()
            staged_output.replace(output)
        return success


class HasGetHeader(Protocol):
    def getheader(self, name: str) -> str | None: ...


def _get_content_size(fsrc: HasGetHeader) -> int | None:
    if not hasattr(fsrc, "getheader"):
        return None
    content_range = fsrc.getheader("Content-Range")
    if content_range is not None:
        parts = content_range.split("/")
        if len(parts) < 2:
            return None
        content_size_header = content_range.split("/")[1]
    else:
        content_size_header = fsrc.getheader("Content-Length")
    if not content_size_header:
        return None
    return int(content_size_header)


class DownloadChunkFunc(EumdacFutureFunc):
    def __call__(
        self,
        job_id: tuple[int, str],
        product: Product,
        entry: str | None,
        output: Path,
        chunk_range: tuple[int, int] | None,
    ) -> None:
        # Create parent path now that it is needed
        log(
            EumdacLogger.LOGLEVEL_TRACE,
            f"Chunk worker {output.name} writing into {output.parent} (aborted={self.aborted})",
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        download_object_str = ""
        job_id_debug_label = str(job_id)
        job_id_label: str = _print_job_id_info(job_id)
        if chunk_range:
            job_id_label = f"{job_id_label} {output.name.replace('.', ' #')}"
        if chunk_range is not None:
            bytes_to_read = chunk_range[1] - chunk_range[0]
            download_object_str = f"chunk {chunk_range}"
            log(
                EumdacLogger.LOGLEVEL_TRACE,
                f"{job_id_debug_label} Downloading {bytes_to_read} bytes of {output} [chunk-based]",
            )
        else:
            bytes_to_read = -1
            download_object_str = "product"
            log(
                EumdacLogger.LOGLEVEL_TRACE,
                f"{job_id_debug_label} Downloading {output} [full-file]",
            )
        max_download_attempts = int(config.download_app_max_chunk_download_attempts)
        download_attempts = 0
        done = False
        while not done:
            download_attempts += 1
            log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_label} Attempt {download_attempts}")
            with output.open("wb") as outf:
                if self.aborted:
                    raise FutureAbortedError()
                try:
                    modified_referer = f"{config.headers['referer']} JobID: {job_id[1]}"
                    with product.open(
                        entry=entry,
                        chunk=chunk_range,
                        custom_headers={
                            "referer": modified_referer,
                        },
                    ) as fsrc:
                        if bytes_to_read == -1:
                            bytes_to_read = _get_content_size(fsrc)
                        log(
                            EumdacLogger.LOGLEVEL_TRACE,
                            f"{job_id_label} Target bytes: {bytes_to_read}",
                        )
                        while True:
                            if self.aborted:
                                raise FutureAbortedError()
                            chunk = fsrc.read(1024 * 1024)
                            _download_speed_tracker.update(1024 * 1024)
                            if not chunk:
                                break
                            try:
                                outf.write(chunk)
                            except OSError as e:
                                log(
                                    logging.ERROR,
                                    f"{job_id_label} Aborting download of {download_object_str}: {e}",
                                )
                                return
                        log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_label} Done downloading")
                except FutureAbortedError:
                    raise
                except (EumdacError, OSError) as e:
                    log(
                        logging.WARNING,
                        f"{job_id_label} Got unexpected exception when downloading, will try to recover: {e}",
                    )

            # Check downloaded size
            downloaded_bytes = output.stat().st_size
            log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_label} Downloaded bytes: {downloaded_bytes}")
            log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_label} Expected bytes:   {bytes_to_read}")
            if downloaded_bytes != bytes_to_read:
                if download_attempts > max_download_attempts:
                    log(
                        logging.ERROR,
                        f"{job_id_label} Download of {download_object_str} failed.",
                    )
                    done = True
                else:
                    log(
                        logging.WARNING,
                        f"{job_id_label} Size mismatch for {download_object_str} (bytes transferred/expected): {downloaded_bytes}/{bytes_to_read}. Trying again... (attempt {download_attempts}/{max_download_attempts})",
                    )
                    if not chunk_range:
                        # Reset target bytes to fetch from the next server response
                        bytes_to_read = -1
            else:
                log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_debug_label} Download {output} finished")
                done = True

        log(EumdacLogger.LOGLEVEL_TRACE, f"{job_id_label} Final size:   {output.stat().st_size}")


def _check_chunks(chunks: Mapping[Path, tuple[int, int]], job_id: str | None = "") -> bool:
    for fname, chunk_range in chunks.items():
        if not fname.exists():
            log(
                logging.ERROR,
                f"{job_id} Error checking chunk {fname}: file does not exist",
            )
            return False
        expected_chunk_size = chunk_range[1] - chunk_range[0]
        if fname.stat().st_size != expected_chunk_size:
            log(
                logging.ERROR,
                f"{job_id} Error checking chunk {fname}: size mismatch, expected {expected_chunk_size}, got {fname.stat().st_size}",
            )
            return False

    return True


def _reassemble_from_chunks(chunks: Mapping[Path, tuple[int, int]], output_fname: Path) -> Path:
    output_fname = Path(output_fname)
    chunkdir = next(iter(chunks)).parent
    with output_fname.open("wb") as binfile:
        for i, _ in enumerate(chunks):
            chunk_file = chunkdir / f"chunk.{i}"
            with chunk_file.open("rb") as chunkfile:
                binfile.write(chunkfile.read())
    return output_fname


def _md5_check(file_to_check: Path, expected_md5: str) -> bool:
    md5sum = md5()
    with file_to_check.open("rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            md5sum.update(chunk)
    return expected_md5 == md5sum.hexdigest()


def _compute_output_path(
    product: Product,
    fsrc_name: str,
    dirs: bool,
    onedir: bool,
    entry: str | None,
    output_dir: Path,
) -> Path:
    fsrc_name = _win_safe_name(fsrc_name)
    output = output_dir / fsrc_name
    if dirs or (entry and not onedir):
        # when the dirs or entry flags are used
        # a subdirectory is created
        # to avoid overwriting common files
        # unless the onedir flag has been provided
        output_subdir = output_dir / f"{_win_safe_name(str(product))}"
        output_subdir.mkdir(exist_ok=True)
        output = output_subdir / fsrc_name
    return output


def _already_present(
    product: Product,
    output: Path,
    job_id: tuple[int, str],
    check_integrity: bool,
) -> bool:
    if output.is_file():
        if check_integrity and product.md5 is not None:
            # md5 check
            md5sum = md5()
            with output.open("rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    md5sum.update(chunk)
            if product.md5 == md5sum.hexdigest():
                log(
                    logging.INFO,
                    f"{_print_job_id_info(job_id)} Skip {output.name}: file already exists and passes integrity check with MD5 (computed/expected): {md5sum.hexdigest()}/{product.md5}",
                )
                return True
            else:
                log(
                    logging.INFO,
                    f"{_print_job_id_info(job_id)} Found existing {output.name}, but failed integrity check with MD5 (computed/expected): {md5sum.hexdigest()}/{product.md5}",
                )
                return False
        else:
            if check_integrity:
                log(
                    logging.WARNING,
                    f"{_print_job_id_info(job_id)} Skipping integrity check: no MD5 metadata found for {output.name}",
                )
            log(
                logging.INFO,
                f"{_print_job_id_info(job_id)} Skip {output}, file already exists",
            )
            return True
    return False


def _print_product(product: Product, output: Path) -> str:
    """Formats the product name for human reading"""
    product_name = _win_safe_name(str(product))
    return (
        product_name
        if _win_safe_name(output.name).find(product_name) > -1
        else str(f"{product_name}/{_win_safe_name(output.name)}")
    )


def _print_job_id_info(job_id: tuple[int, str]) -> str:
    """Formats the Job Id for human reading"""
    return f"Job {job_id[0]}:"


def _win_safe_name(name: str) -> str:
    """Returns the given string as a Windows-safe filename only when running in Windows"""
    if sys.platform.startswith("win"):
        # Make the filename safe for Windows
        return re.sub(r"[/\\?%*:|\"<>\x7F\x00-\x1F]", "_", name)
    else:
        return name
