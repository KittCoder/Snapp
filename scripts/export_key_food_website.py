"""Export a read-only Key Food website snapshot from the local scrape database."""
import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
BOROUGHS = {"Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"}


def write_json(path, value):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    path.write_text(data, encoding="utf-8")
    return hashlib.sha256(data.encode()).hexdigest()[:12]


def export(database, output):
    output.mkdir(parents=True, exist_ok=True)
    directory = []
    new_york = ZoneInfo("America/New_York")
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for full_id, borough, metadata in db.execute("SELECT id, borough, metadata FROM stores ORDER BY borough, id"):
            if not re.fullmatch(r"key_food:[0-9]{1,12}", full_id) or borough not in BOROUGHS:
                raise ValueError(f"Unexpected Key Food store: {full_id}")
            sid = full_id.split(":")[1]
            location = json.loads(metadata)
            if location["store_id"] != sid:
                raise ValueError("Store metadata mismatch")
            products = []
            observed_dates = []
            for pid, name, raw_price, raw_size, observed_at in db.execute("""
                SELECT source_product_id,name,json_extract(payload,'$.raw_price_text'),
                       json_extract(payload,'$.raw_size_text'),observed_at FROM store_products
                WHERE store_id=? ORDER BY name COLLATE NOCASE,source_product_id
            """, (full_id,)):
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", pid):
                    raise ValueError("Unexpected product ID")
                products.append([pid, name, raw_price or None, raw_size or None])
                observed_dates.append(datetime.fromisoformat(observed_at).astimezone(new_york).date().isoformat())
            offers = db.execute("SELECT payload FROM store_offers WHERE store_id=? AND source='deals'", (full_id,)).fetchone()
            sections = []
            if offers:
                data = json.loads(offers[0])
                if str(data["store"]["storeId"]) != sid:
                    raise ValueError("Deal store mismatch")
                for section in data["sections"]:
                    entries = [[d.get("brand"), d.get("title"), d.get("value") or d.get("priceText"),
                                d.get("expires")] for d in section.get("deals", [])]
                    if entries:
                        sections.append([section["title"], entries])
            flyers = []
            for page, url, start, end in db.execute("""
                SELECT page_number,image_url,valid_from,valid_to FROM store_flyer_pages
                WHERE store_id=? ORDER BY valid_from DESC,flyer_id,page_number
            """, (full_id,)):
                parsed = urlparse(url)
                if parsed.scheme != "https" or parsed.netloc != "assets.swiftlycontent.net" or not parsed.path.startswith("/assets/flyer/"):
                    raise ValueError("Unexpected flyer image source")
                flyers.append([page, url, start[:10] if start else None, end[:10] if end else None])
            filename = sid + ".json"
            version = write_json(output / filename, {
                "id": sid, "products": products, "offers": sections, "flyers": flyers,
                "observed": max(observed_dates, default=None),
            })
            coordinates = location["locator_details"]["location"]
            directory.append({"id": f"key_food:{sid}", "store_name": "Key Food",
                              "retailer": "key_food", "address": location["address"], "borough": borough,
                              "zip_code": location["zip_code"], "product_count": len(products),
                              "latitude": coordinates["latitude"],
                              "longitude": coordinates["longitude"], "catalog_file": f"{filename}?v={version}"})
    (output / "locations.js").write_text("window.SNAPP_KEY_FOOD_LOCATIONS = " + json.dumps(directory, ensure_ascii=True, separators=(",", ":")) + ";\n")
    print(f"Exported {len(directory)} store catalogs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "Web" / "key_food")
    args = parser.parse_args()
    export(args.database, args.output)
