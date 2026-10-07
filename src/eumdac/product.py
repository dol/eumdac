"""Module containing the Data Store Product class."""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime
from functools import total_ordering
from typing import TYPE_CHECKING, Dict, Tuple

from urllib3 import HTTPResponse

import eumdac
import eumdac.config
from eumdac.errors import EumdacError, eumdac_raise_for_status
from eumdac.logging import logger
from eumdac.request import get

if TYPE_CHECKING:  # pragma: no cover
    import sys
    from typing import Any, Optional

    if sys.version_info < (3, 9):
        from typing import Generator, MutableMapping, Pattern, Sequence
    else:
        from collections.abc import MutableMapping, Generator, Sequence
        from re import Pattern
    from eumdac.collection import Collection
    from eumdac.datastore import DataStore


@total_ordering
class Product:
    """Product of a Collection in the Data Store

    Attributes:
    -----------
    - `datastore`:
        Reference to the Data Store
    - `download_url`:
        URL to the download endpoint of the Data Store

    Arguments:
    ----------
    - `collection_id`:
        Data Store ID of the collection
    - `product_id`:
        Data Store ID of the product
    - `datastore`:
        Reference to the Data Store
    """

    _id: str
    datastore: DataStore
    collection: Collection
    _sensing_start: Optional[datetime] = None
    _sensing_end: Optional[datetime] = None
    _publication_time: Optional[datetime] = None
    _browse_properties: Optional[Dict[str, Any]] = None
    _download_properties: Optional[Dict[str, Any]] = None
    _geometry: Optional[Dict[str, Any]] = None
    _entries: Optional[Sequence[str]] = None
    _extract_filename: Pattern[str] = re.compile(r'filename="(.*?)"')
    _extract_sensing_time: Pattern[str] = re.compile(
        r"(?P<start>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
        r"\d*Z?[\\/]+"
        r"(?P<end>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
    )
    _extract_ingestion_time: Pattern[str] = re.compile(
        r"(?P<updated>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?"
    )

    def __init__(self, collection_id: str, product_id: str, datastore: DataStore) -> None:
        """
        Init the product from Collection id, Product id, and a Data Store reference
        """
        self._id = product_id
        self.datastore = datastore
        self.collection = self.datastore.get_collection(collection_id)

    def __str__(self) -> str:
        """Return the string representation of the Product id"""
        return str(self._id)

    def __repr__(self) -> str:
        return f"{self.__class__}({self.collection._id}, {self._id})"

    def __eq__(self, other: Any) -> bool:
        """Compare products based on Collection and Product id"""
        return isinstance(other, self.__class__) and (
            self.collection._id,
            self._id,
        ) == (
            other.collection._id,
            other._id,
        )

    def __lt__(self, other: Product) -> bool:
        """Compare products based on Collection and Product id"""
        return (self.collection._id, self._id) < (other.collection._id, other._id)

    def __hash__(self) -> int:
        """Return the hash representation of the product"""
        return hash(repr(self))

    def _parse_browse_properties(
        self, properties: Dict[str, Any], geometry: Optional[Dict[str, Any]]
    ) -> None:
        # Remove collection ID
        properties.pop("parentIdentifier")
        # Bring MD5 to base properties
        if "md5" in properties["extraInformation"]:
            properties.update({"md5": properties["extraInformation"]["md5"]})
        else:
            properties.update({"md5": None})
        self._browse_properties = properties
        # Handle geometry
        if not geometry or len(geometry) == 0:
            self._geometry = None
        else:
            self._geometry = geometry
        # Handle entries
        self._entries = [link["title"] for link in properties["links"]["sip-entries"]]

    def _parse_date_properties(self, properties: dict[str, str | Any]) -> None:
        self._parse_sensing_times(properties["date"])
        self._parse_publication_time(properties["updated"])

    def _ensure_properties(self) -> None:
        if self._browse_properties is not None:
            return
        url = self.datastore.urls.get(
            "datastore",
            "browse product",
            vars={"collection_id": self.collection._id, "product_id": self._id},
        )
        auth = self.datastore.token.auth
        response = get(
            url,
            params={"format": "json"},
            auth=auth,
            headers=eumdac.config.headers,
        )
        eumdac_raise_for_status(
            f"Product {self._id} not found in {self.collection._id}",
            response,
            ProductError,
        )

        # DSSHD-658: Better reporting of parsing errors
        try:
            response_json = response.json()
        except Exception as decode_error:
            logger.debug(f"Failed to parse JSON response: {response.text}")
            raise EumdacError(
                "Could not parse response received from server",
                {"response": response.text, "status_code": response.status_code},
            ) from decode_error

        properties = response_json["properties"]
        geometry: Optional[dict[str, Any]] = None
        if "geometry" in response_json:
            geometry = response_json["geometry"]

        self._parse_browse_properties(properties, geometry)

    def _ensure_download_properties(self) -> None:
        if self._download_properties is not None:
            return
        url = self.datastore.urls.get(
            "datastore",
            "download product metadata",
            vars={"collection_id": self.collection._id, "product_id": self._id},
        )
        auth = self.datastore.token.auth
        response = get(
            url,
            params={"format": "json"},
            auth=auth,
            headers=eumdac.config.headers,
        )
        eumdac_raise_for_status(
            f"Product {self._id} not found in {self.collection._id}",
            response,
            ProductError,
        )
        response_data = response.json()
        download_properties = response_data["properties"]
        self._download_properties = download_properties

    def _ensure_sensing_publication_dates(self) -> None:
        """Sensing start date"""
        if self._sensing_start and self._sensing_end:
            return

        self._ensure_properties()
        if self._browse_properties is not None:
            self._parse_sensing_times(self._browse_properties["date"])
            self._parse_publication_time(self._browse_properties["updated"])

    def _parse_sensing_times(self, times_str: str) -> None:
        try:
            m = self._extract_sensing_time.search(times_str)
            if m:
                sensing_time = m.groupdict()
            else:
                sensing_time = {"start": datetime.min.isoformat(), "end": datetime.min.isoformat()}
            # Prepare sensing start
            sensing_start = sensing_time["start"]
            if len(sensing_start) > 19:
                sensing_start = sensing_start.ljust(26, "0")
            self._sensing_start = datetime.fromisoformat(sensing_start)
            # Prepare sensing end
            sensing_end = sensing_time["end"]
            if len(sensing_end) > 19:
                sensing_end = sensing_end.ljust(26, "0")
            self._sensing_end = datetime.fromisoformat(sensing_end)
        except Exception as e:
            raise ProductError(
                f"Couldn't parse sensing times from received value: {times_str}"
            ) from e

    def _parse_publication_time(self, time_str: str) -> None:
        m = self._extract_ingestion_time.search(time_str)
        if m:
            ingestion_time = m.groupdict()
        else:
            ingestion_time = {"updated": datetime.min.isoformat()}
        ingestion_time = ingestion_time["updated"]
        if len(ingestion_time) > 19:
            ingestion_time = ingestion_time.ljust(26, "0")
        self._publication_time = datetime.fromisoformat(ingestion_time)

    @property
    def sensing_start(self) -> datetime:
        """Sensing start time for the product"""
        self._ensure_sensing_publication_dates()
        if self._sensing_start:
            return self._sensing_start
        return datetime.min

    @property
    def sensing_end(self) -> datetime:
        """Sensing start time for the product"""
        self._ensure_sensing_publication_dates()
        if self._sensing_end:
            return self._sensing_end
        return datetime.min

    @property
    def satellite(self) -> str:
        """Platform or Mission related to the product"""
        self._ensure_properties()
        if self._browse_properties:
            satellites = [
                acquisition["platform"]["platformShortName"]
                for acquisition in self._browse_properties["acquisitionInformation"]
            ]
            return ", ".join(satellites)
        return ""

    @property
    def instrument(self) -> str:
        """Instrument related to the product"""
        self._ensure_properties()
        if self._browse_properties:
            instruments = [
                acquisition["instrument"]["instrumentShortName"]
                for acquisition in self._browse_properties["acquisitionInformation"]
            ]
            return ", ".join(instruments)
        return ""

    @property
    def size(self) -> int:
        """Size of the product as reported by its metadata"""
        self._ensure_properties()
        if self._browse_properties:
            return self._browse_properties["productInformation"]["size"]
        return -1

    @property
    def file_size(self) -> Optional[int]:
        """Size of the product as reported by the downloaded file size, in bytes"""
        with self.open(chunk=(0, 1)) as fsrc:
            if not hasattr(fsrc, "getheader"):
                return None

            content_range = fsrc.getheader("Content-Range")
            if content_range is not None:
                content_size_header = content_range.split("/")[1]
            else:
                content_size_header = fsrc.getheader("Content-Length")
            if not content_size_header:
                return None
            return int(content_size_header)

    @property
    def acronym(self) -> str:
        """Acronym or Product Type of the product"""
        self._ensure_properties()
        if self._browse_properties:
            return self._browse_properties["productInformation"]["productType"]
        return ""

    @property
    def product_type(self) -> str:
        """Product Type or Acronym of the product"""
        return self.acronym

    @property
    def timeliness(self) -> Optional[str]:
        """Timeliness of the product"""
        self._ensure_properties()
        if (
            self._browse_properties
            and "timeliness" in self._browse_properties["productInformation"]
        ):
            return str(self._browse_properties["productInformation"]["timeliness"])
        else:
            # Timeliness may not always be in the browse properties, it may be in the download ones
            self._ensure_download_properties()
            if (
                self._download_properties
                and "timeliness" in self._download_properties["productInformation"]
            ):
                return str(self._download_properties["productInformation"]["timeliness"])
        return None

    @property
    def md5(self) -> Optional[str]:
        """MD5 checksum of the product SIP"""
        self._ensure_properties()
        if self._browse_properties:
            return self._browse_properties["md5"]
        return None

    @property
    def processingTime(self) -> Optional[str]:
        """Processing time"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and "processingDate"
            in self._download_properties["productInformation"]["processingInformation"]
        ):
            return self._download_properties["productInformation"]["processingInformation"][
                "processingDate"
            ]
        return None

    @property
    def processorVersion(self) -> Optional[str]:
        """Processor version"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and "processorVersion"
            in self._download_properties["productInformation"]["processingInformation"]
        ):
            return self._download_properties["productInformation"]["processingInformation"][
                "processorVersion"
            ]
        return None

    @property
    def format(self) -> Optional[str]:
        """Format"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and "format" in self._download_properties["productInformation"]["processingInformation"]
        ):
            return self._download_properties["productInformation"]["processingInformation"][
                "format"
            ]
        return None

    @property
    def qualityStatus(self) -> Optional[str]:
        """Quality status"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and "qualityStatus"
            in self._download_properties["productInformation"]["qualityInformation"]
        ):
            return self._download_properties["productInformation"]["qualityInformation"][
                "qualityStatus"
            ]
        return None

    @property
    def ingested(self) -> Optional[datetime]:
        """Publication time for the product"""
        self._ensure_sensing_publication_dates()
        return self._publication_time

    @property
    def orbit_type(self) -> Optional[str]:
        """Orbit Type (GEO/LEO)"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and "orbitType" in self._download_properties["acquisitionInformation"][0]["platform"]
        ):
            return self._download_properties["acquisitionInformation"][0]["platform"]["orbitType"]
        return None

    @property
    def orbit_is_LEO(self) -> bool:
        """Is Orbit Type LEO?"""
        self._ensure_download_properties()
        return self.orbit_type == "LEO"

    @property
    def orbit_number(self) -> Optional[int]:
        """Orbit Number of LEO product"""
        self._ensure_properties()
        if (
            self._browse_properties
            and "orbitNumber"
            in self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"]
        ):
            return self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "orbitNumber"
            ]
        return None

    @property
    def orbit_direction(self) -> Optional[str]:
        """Orbit Direction of LEO product"""
        self._ensure_properties()
        if (
            self._browse_properties
            and "orbitDirection"
            in self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"]
        ):
            return self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "orbitDirection"
            ]
        return None

    @property
    def relative_orbit(self) -> Optional[int]:
        """Relative Orbit Number of LEO product"""
        self._ensure_properties()
        if (
            self._browse_properties
            and "relOrbitStart"
            in self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"]
        ):
            return self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "relOrbitStart"
            ]
        elif (
            self._browse_properties
            and "relativeOrbitNumber"
            in self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"]
        ):
            return self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "relativeOrbitNumber"
            ]
        else:
            return None

    @property
    def cycle_number(self) -> Optional[int]:
        """Cycle Number of LEO product"""
        self._ensure_properties()
        if (
            self._browse_properties
            and "cycleNumber"
            in self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"]
        ):
            return self._browse_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "cycleNumber"
            ]
        return None

    @property
    def is_mtg(self) -> bool:
        """Is MTG collection?"""
        self._ensure_download_properties()
        if self._download_properties:
            return (
                "mtgCoverage"
                in self._download_properties["acquisitionInformation"][0]["acquisitionParameters"]
            )
        return False

    @property
    def repeat_cycle(self) -> Optional[str]:
        """Repeat cycle number (only for MTG products)"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and self.is_mtg
            and "repeatCycleIdentifier"
            in self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]
        ):
            return self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]["repeatCycleIdentifier"]
        return None

    @property
    def region_coverage(self) -> Optional[str]:
        """Region Coverage (only for MTG products)"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and self.is_mtg
            and "majorRegionCoverage"
            in self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]
        ):
            return self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]["majorRegionCoverage"]
        return None

    @property
    def subregion_identifier(self) -> Optional[str]:
        """Sub-Region (only for MTG products)"""
        self._ensure_download_properties()
        if (
            self._download_properties
            and self.is_mtg
            and "subRegionIdentifier"
            in self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]
        ):
            return self._download_properties["acquisitionInformation"][0]["acquisitionParameters"][
                "mtgCoverage"
            ]["subRegionIdentifier"]
        return None

    @property
    def metadata(self) -> MutableMapping[str, Any]:
        """Product metadata"""
        self._ensure_properties()
        self._ensure_download_properties()
        return {
            "geometry": self._geometry.copy() if self._geometry else None,
            "properties": self._browse_properties.copy() if self._browse_properties else None,
            "download_properties": (
                self._download_properties.copy() if self._download_properties else None
            ),
        }

    @property
    def entries(self) -> Sequence[str]:
        """Files inside the product"""
        self._ensure_properties()
        if not self._entries:
            return []
        else:
            return tuple(self._entries)

    @property
    def url(self) -> str:
        """URL of the product"""
        access_token = None
        if hasattr(self.datastore.token, "access_token"):
            access_token = str(self.datastore.token.access_token)

        url = self.datastore.urls.get(
            "datastore",
            "download product",
            vars={"collection_id": self.collection._id, "product_id": self._id},
        )
        download_url = str(url)
        if access_token is not None:
            download_url += "?access_token=" + access_token

        return download_url

    @contextmanager
    def open(
        self,
        entry: Optional[str] = None,
        chunk: Optional[Tuple[int, int]] = None,
        custom_headers: Optional[Dict[str, str]] = None,
    ) -> Generator[ProductResponse, None, None]:
        """Opens a stream to download the product content.

        Note:
            A Data Store product refers to a zip archive containing the data.

        Arguments:
            - `entry` (optional):
                specific file inside the product
            - `chunk` (optional):
                Byte range to download as (start, end). If None, downloads the full content.
            - `custom_headers` (optional):
                Additional HTTP headers to include in the request.

        Yields:
            Generator[IO[bytes]]: Chunks of the downloaded content.
        """
        url = self.datastore.urls.get(
            "datastore",
            "download product",
            vars={"collection_id": self.collection._id, "product_id": self._id},
        )
        auth = self.datastore.token.auth
        params = None
        if entry is not None:
            url += "/entry"
            params = {"name": entry}

        headers = eumdac.config.headers.copy()
        if chunk:
            headers = {**headers, "Range": f"bytes={chunk[0]}-{chunk[1]-1}"}
        if custom_headers:
            headers.update(custom_headers)

        with get(
            url,
            auth=auth,
            params=params,
            stream=True,
            headers=headers,
        ) as response:
            eumdac_raise_for_status(
                f"Could not download Product {self._id} of Collection {self.collection._id}",
                response,
                ProductError,
            )
            if "Content-Disposition" in response.headers:
                match = self._extract_filename.search(response.headers["Content-Disposition"])
                filename = match.group(1) if match else "unknown"
            else:
                filename = self.metadata["properties"]["identifier"]
            response.raw.name = filename
            response.raw.decode_content = True
            yield response.raw


class ProductResponse(HTTPResponse):
    name: str
    decode_content: bool


class ProductError(EumdacError):
    """Errors related to products"""
