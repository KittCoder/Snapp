import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from key_food_catalog import CatalogRegistryWithKeyFood
from store_comparison import BasketComparison


class KeyFoodCatalogTests(unittest.TestCase):
    def test_shopping_and_recipe_matches_stay_with_selected_location(self):
        registry = CatalogRegistryWithKeyFood(object())
        shopping_engine = BasketComparison(registry)
        recipe_engine = BasketComparison(registry)
        recipe = {"ingredients": ["1 cup milk", "2 eggs", "1 lb ground beef", "1 cup fictional moonroot"]}
        selections = {}
        for store_id in ("key_food:1766", "key_food:1323"):
            with self.subTest(store=store_id):
                catalog, = registry.select([store_id])
                products = {row[0] for row in json.loads(catalog.path.read_text())["products"]}
                shopping, = shopping_engine.compare([recipe], [store_id])["stores"]
                preview, = recipe_engine.compare_recipes([recipe], store_id)
                self.assertEqual(shopping["product_selections"], preview["product_selections"])
                self.assertEqual(shopping["id"], store_id)
                self.assertEqual(shopping["ingredients_matched"], 3)
                self.assertEqual(shopping["ingredients_unmatched"][0]["ingredients"], ["1 cup fictional moonroot"])
                self.assertEqual(shopping["checkout_total_known"], 0)
                self.assertFalse(shopping["complete"])
                self.assertIsNone(shopping["basket_total"])
                selected = shopping["product_selections"]
                self.assertTrue(all(p["product_id"] in products and p["store_id"] == catalog.metadata.store_id
                                    and p["checkout_cost"] is None for p in selected))
                egg, = [p for p in selected if p["ingredients"] == ["2 eggs"]]
                self.assertNotIn("nog", egg["product_name"].lower())
                selections[store_id] = [p["product_id"] for p in selected]
        self.assertNotEqual(selections["key_food:1766"], selections["key_food:1323"])

    def test_frontend_host_matches_only_key_food_using_the_selected_location(self):
        entry = Path(__file__).resolve().parents[2] / "api" / "key-food.py"
        with patch.dict(sys.modules, {"model": None}), runpy.run_path(str(entry))["app"].test_client() as client:
            url = "/api/key-food"
            recipe = {"ingredients": ["2 eggs", "1 pound ground beef", "fictional moonroot"]}
            shopping = client.post(url, json={"store_ids": ["key_food:1766"], "recipes": [recipe]})
            details = client.post(url, json={"store_id": "key_food:1766", "recipes": [recipe]})
            self.assertEqual((shopping.status_code, details.status_code), (200, 200))
            basket, = shopping.json["stores"]
            estimate, = details.json["prices"]
            self.assertEqual(basket["id"], "key_food:1766")
            self.assertIsNone(basket["basket_total"])
            self.assertEqual(basket["ingredients_matched"], 2)
            self.assertEqual(basket["product_selections"], estimate["product_selections"])
            self.assertEqual(client.post(url, json={
                "store_ids": ["ctown:PS41_311"], "recipes": [recipe]
            }).status_code, 400)
