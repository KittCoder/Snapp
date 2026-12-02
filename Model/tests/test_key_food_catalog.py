import json
import unittest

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
