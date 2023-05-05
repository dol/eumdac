"""Module contianing the data tailor class"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import requests
import threading

from eumdac.customisation import Customisation
from eumdac.errors import EumdacError, eumdac_raise_for_status
from eumdac.tailor_models import Chain, DataTailorCRUD, Filter, Quicklook, RegionOfInterest
from eumdac.logging import logger
import eumdac.common

if TYPE_CHECKING:  # pragma: no cover
    import sys
    from typing import Any, Optional

    from eumdac.product import Product
    from eumdac.token import AccessToken, URLs

    if sys.version_info < (3, 9):
        from typing import Iterable, Mapping, Sequence
    else:
        from collections.abc import Iterable, Mapping, Sequence


class DataTailor:
    token: AccessToken
    urls: URLs
    chains: DataTailorCRUD
    filters: DataTailorCRUD
    rois: DataTailorCRUD
    quicklooks: DataTailorCRUD
    _info: Optional[Mapping[str, Any]] = None
    _user_info: Optional[Mapping[str, Any]] = None

    def __init__(self, token: AccessToken) -> None:
        self.token = token
        self.urls = token.urls
        self.chains = DataTailorCRUD(self, Chain)
        self.filters = DataTailorCRUD(self, Filter)
        self.rois = DataTailorCRUD(self, RegionOfInterest)
        self.quicklooks = DataTailorCRUD(self, Quicklook)
        self.lock = threading.Lock()

    @property
    def customisations(self) -> Sequence[Customisation]:
        url = self.urls.get("tailor", "customisations")
        response = requests.get(
            url,
            auth=self.token.auth,
            headers=eumdac.common.headers,
        )
        eumdac_raise_for_status("Could not get customisations", response, DataTailorError)
        customisations = response.json()["data"]
        return [Customisation.from_properties(properties, self) for properties in customisations]

    @property
    def info(self) -> Mapping[str, Any]:
        if self._info is None:
            url = self.urls.get("tailor", "info")
            auth = self.token.auth
            response = requests.get(
                url,
                auth=auth,
                headers=eumdac.common.headers,
            )
            eumdac_raise_for_status("Could not get info", response, DataTailorError)
            self._info = response.json()
        return self._info

    @property
    def user_info(self) -> Mapping[str, Any]:
        if self._user_info is None:
            url = self.urls.get("tailor", "user info")
            auth = self.token.auth
            response = requests.get(
                url,
                auth=auth,
                headers=eumdac.common.headers,
            )
            eumdac_raise_for_status("Could not get user_info", response, DataTailorError)
            self._user_info = response.json()
        return self._user_info

    @property
    def quota(self) -> Mapping[str, Any]:
        url = self.urls.get("tailor", "report quota")
        auth = self.token.auth
        response = requests.get(
            url,
            auth=auth,
            headers=eumdac.common.headers,
        )
        eumdac_raise_for_status("Could not get quota", response, DataTailorError)
        return response.json()

    @property
    def usage_percentage(self):
        user_name = self.user_info["username"]
        quota_info = self.quota["data"][user_name]
        return quota_info["space_usage_percentage"]
    
    def show_customisations(self):
        spacing = "{:<10} {:<15} {:<10}"
        print(f"***Displaying {len(self.customisations)} customisations***")
        print(spacing.format("ID", "Product_type", "Status"))
        print(spacing.format("-----", "-----", "-----"))
        for custom in self.customisations:
            print(spacing.format(custom._id, custom.product_type, custom.status))

    def get_option(self, options, header="Options"):
        print(header)
        for op in options:
            print(op, options[op])
        return input("> ")
        
    def quota_warning(self):
        self.lock.acquire()
        logger.warning(f"Close to reach maximum quota ({self.usage_percentage}%)")
        options = {
            "1.": "Abort downloads",
            "2.": "See and/or delete customisations",
            "3.": "Continue"
        }
        while True:
            op = self.get_option(options)
            if op.startswith('1'):
                sys.exit(1)
            elif op.startswith('2'):
                self.show_customisations()
                delete_ops = {
                    "1.": "Delete by ID",
                    "2.": "Delete by product type",
                    "3.": "Delete by status",
                    "4.": "Delete all",
                    "5.": "No"
                }
                op = self.get_option(delete_ops, header="Do you want to delete customisations?")
                if op.startswith('1'):
                    id = input("ID: ")
                    [custom.delete() for custom in self.customisations if custom._id == id]
                elif op.startswith('2'):
                    type = input("Product type: ")
                    [custom.delete() for custom in self.customisations if custom.product_type == type]
                elif op.startswith('3'):
                    status = input("Status: ")
                    [custom.delete() for custom in self.customisations if custom.status == status]
                elif op.startswith('4'):
                    [custom.delete() for custom in self.customisations if custom.status != 'FINISHED']
                else:
                    break
            else:
                break
        self.lock.release()
        
    def get_customisation(self, cutomisation_id: str) -> Customisation:
        return Customisation(cutomisation_id, self)

    def new_customisation(self, product: Product, chain: Chain) -> Customisation:
        (customisation,) = self.new_customisations([product], chain)
        return customisation

    def new_customisations(
        self, products: Iterable[Product], chain: Chain
    ) -> Sequence[Customisation]:
        product_paths = "|||".join(
            self.urls.get(
                "datastore",
                "download product",
                vars={
                    "product_id": product._id,
                    "collection_id": product.collection._id,
                },
            )
            for product in products
        )
        params = {"product_paths": product_paths, "access_token": str(self.token)}
        if isinstance(chain, str):
            params["chain_name"] = chain
        else:
            params["chain_config"] = json.dumps(chain.asdict())
        
        # CHECK QUOTA BEFORE ADDING ATTEMPT.
        if self.usage_percentage > 90:
            self.quota_warning() 
        
        response = requests.post(
            self.urls.get("tailor", "customisations"),
            auth=self.token.auth,
            params=params,
            headers=eumdac.common.headers,
        )
        eumdac_raise_for_status("Could not add customizations", response, DataTailorError)

        customisation_ids = response.json()["data"]
        return [self.get_customisation(customisation_id) for customisation_id in customisation_ids]


class DataTailorError(EumdacError):
    """Errors related to DataTailor operations"""
