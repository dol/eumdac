"""
Module: eumdac.futures

This module defines classes for managing a custom thread pool executor with cooperative function handling.

Classes:
- EumdacFutureFunc: Represents a callable function with cooperative handling.
- EumdacThreadPoolExecutor: Extends ThreadPoolExecutor to manage cooperative function execution.

Usage:
1. Create instances of EumdacFutureFunc to define callable functions with cooperative handling.
2. Use EumdacThreadPoolExecutor to submit functions to a thread pool with cooperative handling.
"""

import concurrent.futures
from typing import Any

from eumdac.logging import logger


class EumdacFutureFunc:
    """EUMDAC-specific future base class wrapping a callable function

    Attributes:
    -----------
    - `aborted`: bool
        Flag for controlling the set of futures in a coordinated way
    """

    def __init__(self) -> None:
        """
        Initialize the EumdacFutureFunc object.
        """
        self.aborted = False

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """
        Placeholder for the callable function. Must be implemented in subclasses.

        Raises:
        - NotImplementedError: If the method is called directly without being implemented in a subclass.
        """
        raise NotImplementedError()

    def abort(self) -> None:
        """
        Mark the future as aborted, signaling it needs to stop.
        This needs to be handled cooperatively in the subclasses.
        """
        logger.trace(f"{self} abort request received")
        self.aborted = True


class EumdacThreadPoolExecutor(concurrent.futures.ThreadPoolExecutor):
    """
    EUMDAC-specific thread pool executor for coordinating futures
    """

    def __init__(self, *args: Any, name: str = "unnamed", **kwargs: Any) -> None:
        """
        Initialize the EumdacThreadPoolExecutor object.

        Attributes:
        - functors (list[EumdacFutureFunc]): List to store EumdacFutureFunc instances.
        """
        self.functors: list[EumdacFutureFunc] = []
        self.shutdown_requested = False
        self.name = name
        super().__init__(*args, **kwargs)

    def pool_shutdown(self) -> None:
        """
        Abort all functions in the 'functors' list and ask them to gracefully shut down.
        """
        self.shutdown_requested = True
        logger.debug(f"[{self.name}] pool_shutdown start, {len(self.functors)} functors")
        for f in self.functors:
            logger.trace(f"[{self.name}] aborting {f}")
            f.abort()
        logger.debug(f"[{self.name}] pool_shutdown done, workers drained")
        return super().shutdown(wait=True, cancel_futures=True)

    def pool_submit(
        self, fn: EumdacFutureFunc, *args: Any, **kwargs: Any
    ) -> "concurrent.futures.Future[Any] | None":
        """
        Submit a function to the thread pool executor and add it to the 'functors' list.

        Args:
        - fn (EumdacFutureFunc): The function to be submitted.
        - *args: Variable length argument list.
        - **kwargs: Arbitrary keyword arguments.

        Returns:
        - concurrent.futures.Future[Any]: A Future object representing the execution of the submitted function.
        """
        self.functors.append(fn)
        if self.shutdown_requested:
            return None
        return super().submit(fn, *args, **kwargs)


class FutureAbortedError(Exception):
    pass
