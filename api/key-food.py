"""Serve the Key Food snapshot shipped with this frontend."""
from pathlib import Path
import sys

from flask import Flask, jsonify, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Model"))

from key_food_catalog import CatalogRegistryWithKeyFood
from store_catalogs import CatalogError
from store_comparison import BasketComparison


class KeyFoodOnly:
    def select(self, ids):
        raise CatalogError("Choose a Key Food location from the store finder")


comparison = BasketComparison(CatalogRegistryWithKeyFood(KeyFoodOnly()))
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024


@app.post("/api/key-food")
def match():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Send a JSON object"), 400
    recipes = body.get("recipes")
    pantry = body.get("pantry_items")
    try:
        if set(body) <= {"store_id", "recipes", "pantry_items"} and "store_id" in body:
            store_id = body["store_id"]
            prices = comparison.compare_recipes(recipes, store_id, pantry_items=pantry)
            return jsonify(store_id=store_id, prices=prices)
        if set(body) <= {"store_ids", "recipes", "pantry_items"} and "store_ids" in body:
            ids = body["store_ids"]
            if not isinstance(ids, list) or len(ids) != 1:
                raise CatalogError("Choose one Key Food location")
            return jsonify(comparison.compare(recipes, ids, pantry_items=pantry))
        raise CatalogError("Choose a store and supply recipe ingredients")
    except CatalogError as error:
        return jsonify(error=str(error)), 400
