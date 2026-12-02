"""Bundled, location-specific Key Food listings for ingredient matching."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from functools import lru_cache

from ingredient_normalization import extract_product_features
from store_catalogs import CatalogError, ROOT, StoreMetadata, digest
from product_compatibility import DEFAULT_OVERRIDES_PATH

DIRECTORY = ROOT / "Web" / "key_food"
PRODUCT_URL = "https://www.keyfood.com/product/"


@dataclass(frozen=True)
class KeyFoodMetadata(StoreMetadata):
    latitude: float | None = None
    longitude: float | None = None

    def public(self):
        return {**super().public(), "latitude": self.latitude, "longitude": self.longitude,
                "catalog_scope": "partial_listings"}


class KeyFoodCatalog:
    def __init__(self, location, override_hash):
        sid = re.fullmatch(r"key_food:([0-9]{1,12})", location["id"])
        if not sid:
            raise CatalogError("Invalid bundled Key Food location")
        sid = sid[1]
        file = re.fullmatch(rf"{sid}\.json\?v=([a-f0-9]{{12}})", location["catalog_file"])
        if not file:
            raise CatalogError("Invalid bundled Key Food file")
        self.path = DIRECTORY / f"{sid}.json"
        self.lock = threading.RLock()
        self.override_hash = override_hash
        self.metadata = KeyFoodMetadata(
            id=location["id"], retailer="key_food", store_id=sid, store_name="Key Food",
            address=location["address"], borough=location["borough"], zip_code=location["zip_code"],
            product_count=location["product_count"], inventory_version=file[1], verified_at=None,
            catalog_source=f"https://www.keyfood.com/stores/{sid}",
            latitude=location["latitude"], longitude=location["longitude"],
        )

    def current(self):
        overrides = digest(DEFAULT_OVERRIDES_PATH) if DEFAULT_OVERRIDES_PATH.exists() else None
        return overrides == self.override_hash and self.path.is_file() and digest(self.path).startswith(
            self.metadata.inventory_version)

    def request_catalog(self, recipes):
        prepared = self.prepare()
        prepared.builder()._basket_cache.clear()
        return prepared

    @lru_cache(maxsize=3)
    def prepare(self):
        from supabase_store_catalog import RequestCatalog

        payload = self.path.read_bytes()
        if not hashlib.sha256(payload).hexdigest().startswith(self.metadata.inventory_version):
            raise CatalogError("Bundled Key Food snapshot changed")
        catalog = json.loads(payload)
        products = catalog["products"]
        if (catalog["id"] != self.metadata.store_id or len(products) != self.metadata.product_count
                or len({row[0] for row in products}) != len(products)):
            raise CatalogError("Bundled Key Food store or product count mismatch")
        rows = []
        for pid, name, _displayed_price in products:
            # Public listings supply neither a verified checkout price basis nor availability.
            # Use product names for the existing matcher and leave prices out of its inputs.
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", pid):
                raise CatalogError("Invalid bundled Key Food product ID")
            source = {"name": name, "retailer": "key_food",
                      "store_id": self.metadata.store_id, "source_url": PRODUCT_URL + pid}
            # Keep the compound beverage name distinct from the ingredient egg.
            feature = extract_product_features(
                {"name": re.sub(r"\begg nog\b", "eggnog", name, flags=re.I),
                 "id": pid, "source_id": pid, "source": "key-food-listing"},
                listed_product=True,
            )
            feature["original_product_name"] = name
            rows.append({"feature_json": feature, "source_json": source})
        return RequestCatalog(self.metadata, rows)


class CatalogRegistryWithKeyFood:
    """Add bundled locations to the existing verified-store registry."""
    def __init__(self, registry):
        self.registry = registry
        prefix = "window.SNAPP_KEY_FOOD_LOCATIONS = "
        manifest = (DIRECTORY / "locations.js").read_text().strip()
        if not manifest.startswith(prefix) or not manifest.endswith(";"):
            raise CatalogError("Bundled Key Food manifest unavailable")
        locations = json.loads(manifest[len(prefix):-1])
        override_hash = digest(DEFAULT_OVERRIDES_PATH) if DEFAULT_OVERRIDES_PATH.exists() else None
        self.key_food = {location["id"]: KeyFoodCatalog(location, override_hash) for location in locations}
        if len(self.key_food) != len(locations):
            raise CatalogError("Duplicate bundled Key Food store")

    def select(self, ids):
        # Leave validation for the existing inventories to their registry.
        if not isinstance(ids, list) or not all(isinstance(sid, str) for sid in ids):
            return self.registry.select(ids)
        external_ids = [sid for sid in ids if sid not in self.key_food]
        external = {c.metadata.id: c for c in self.registry.select(external_ids)} if external_ids else {}
        if not ids:
            raise CatalogError("Choose at least one store")
        return [self.key_food[sid] if sid in self.key_food else external[sid] for sid in dict.fromkeys(ids)]

    def all_current(self, catalogs):
        external = [c for c in catalogs if c.metadata.id not in self.key_food]
        if external:
            valid = (self.registry.all_current(external) if hasattr(self.registry, "all_current")
                     else all(c.current() for c in external))
            if not valid:
                return False
        return all(c.current() for c in catalogs if c.metadata.id in self.key_food)

    def public(self):
        return [*self.registry.public(), *(c.metadata.public() for c in self.key_food.values())]
