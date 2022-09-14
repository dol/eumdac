import re
import threading
import yaml

from datetime import datetime
from pathlib import Path
from typing import *
from eumdac.config import get_config_dir
from eumdac.datatailor import DataTailor
from eumdac.errors import EumdacError
from eumdac.tailor_models import Chain
from eumdac.product import Product


class Order:
    def __init__(self, order_file: Path):
        self._order_file = order_file
        self._lock = threading.Lock()

    def initialize(
        self,
        chain: Optional[Chain],
        products: Iterable[Product],
        output_dir: Path,
        file_pattern: Optional[Iterable[str]],
    ) -> None:
        self._chain = chain
        self._products = products
        self._output_dir = output_dir
        self._file_patterns = file_pattern

        order_info: Dict[str, Any] = {
            "file_patterns": file_pattern,
            "output_dir": str(output_dir.resolve()),
        }

        if chain:
            order_info["type"] = "tailor"
            order_info["chain"] = chain.asdict()
            order_info["max_workers"] = 3
            order_info["products_to_process"] = {
                p._id: {
                    "col_id": p.collection._id,
                    "server_state": "UNSUBMITTED",
                    "customisation": None,
                }
                for p in products
            }
        else:
            order_info["type"] = "download"
            order_info["products_to_process"] = {
                p._id: {
                    "col_id": p.collection._id,
                }
                for p in products
            }

        with self._lock:
            with self._order_file.open("w") as orf:
                yaml.dump(
                    order_info,
                    orf,
                )

    def __str__(self) -> str:
        return Path(self._order_file).stem

    def deserialize(self) -> Dict[str, Any]:
        with self._order_file.open("r") as orf:
            return yaml.safe_load(orf)

    def _serialize(self, order_dict: Dict[str, Any]) -> None:
        with self._order_file.open("w") as orf:
            yaml.dump(order_dict, orf)

    def remote_delete_failed(self, datatailor: DataTailor) -> None:
        with self._lock:
            order_dict = self.deserialize()
            for p_id, p_info in order_dict["products_to_process"].items():
                if p_info["server_state"] == "FAILED":
                    customisation_id = p_info["customisation"]
                    if customisation_id:
                        try:
                            customisation = datatailor.get_customisation(customisation_id)
                            customisation.delete()
                        except EumdacError:
                            continue

    def update(
        self,
        customisation_id: str,
        product_id: str,
        status: Optional[str] = None,
        download_states: Optional[Dict[str, str]] = None,
        max_workers: int = 3,
    ) -> None:
        with self._lock:
            order = self.deserialize()
            order["max_workers"] = max_workers
            if status:
                order["products_to_process"][product_id]["server_state"] = status
            if download_states:
                order["products_to_process"][product_id]["download_states"] = download_states
            order["products_to_process"][product_id]["customisation"] = customisation_id
            self._serialize(order)

    def set_num_workers(self, number: int) -> None:
        with self._lock:
            order = self.deserialize()
            order["max_workers"] = number
            self._serialize(order)


def get_order_dir() -> Path:
    order_dir = get_config_dir() / "orders"
    order_dir.mkdir(exist_ok=True, parents=True)
    return order_dir


def highest_number_in_order_filenames(file_paths: Iterable[Path]) -> int:
    number_pattern = re.compile(r".*#([\d]+).yml")
    order_numbers = [int(number_pattern.findall(fname.name)[0]) for fname in file_paths]
    return max(order_numbers)


def highest_prefix_in_order_filenames(file_paths: Iterable[Path]) -> str:
    return max([fpath.stem.split("#")[0] for fpath in file_paths])


def all_order_filenames(prefix: str = "") -> Iterable[Path]:
    order_dir = get_order_dir()
    glob = f"*.yml"
    if len(prefix) > 0:
        glob = f"{prefix}#*.yml"

    return order_dir.glob(glob)


def latest_order_file() -> Path:
    filepaths = all_order_filenames()
    prefix = highest_prefix_in_order_filenames(filepaths)
    filepaths = all_order_filenames(prefix)
    number = highest_number_in_order_filenames(filepaths)
    return get_order_dir() / Path(f"{prefix}#{number:04d}.yml")


def new_order_filename() -> Path:
    order_prefix = f"{datetime.now().strftime('%Y-%m-%d')}"

    all_filenames = list(all_order_filenames(order_prefix))

    if len(all_filenames) < 1:
        return get_order_dir() / Path(f"{order_prefix}#{1:04d}.yml")

    highest_existing_number = highest_number_in_order_filenames(all_filenames)

    return get_order_dir() / Path(f"{order_prefix}#{int(highest_existing_number)+1:04d}.yml")
