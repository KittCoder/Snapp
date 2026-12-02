import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from key_food_catalog import CatalogRegistryWithKeyFood, listing_package, listing_price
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
                self.assertGreater(shopping["checkout_total_known"], 0)
                self.assertFalse(shopping["complete"])
                self.assertIsNone(shopping["basket_total"])
                selected = shopping["product_selections"]
                self.assertTrue(all(p["product_id"] in products and p["store_id"] == catalog.metadata.store_id
                                    for p in selected))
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
            self.assertGreater(basket["checkout_total_known"], 0)
            self.assertEqual(basket["product_selections"], estimate["product_selections"])
            self.assertEqual(client.post(url, json={
                "store_ids": ["ctown:PS41_311"], "recipes": [recipe]
            }).status_code, 400)

    def test_avenue_a_uses_raw_ingredients_and_its_own_prices_and_sizes(self):
        engine = BasketComparison(CatalogRegistryWithKeyFood(object()))
        ingredients = [
            "1 onion finely chopped", "2 eggs", "3 cloves garlic peeled",
            "3 pound turkey ground", "1 cup zucchini grated",
            "1/4 cup seasoned bread crumbs", "1/4 cup parsley fresh chopped",
        ]
        basket, = engine.compare([{"ingredients": ingredients}], ["key_food:566"])["stores"]
        products = {row["ingredients"][0]: row for row in basket["product_selections"]}
        self.assertEqual(len(products), 7)
        self.assertNotIn("fried", products[ingredients[0]]["product_name"].lower())
        self.assertIn("peeled", products[ingredients[2]]["product_name"].lower())
        self.assertNotIn("waffle", products[ingredients[4]]["product_name"].lower())
        self.assertIn("zucchini", products[ingredients[4]]["product_name"].lower())
        self.assertEqual(products[ingredients[3]]["packages_needed"], 3)
        self.assertEqual(products[ingredients[3]]["package_size"], "16 ounce")
        garlic = products[ingredients[2]]
        self.assertEqual(garlic["catalog_price_basis"], "weight")
        self.assertAlmostEqual(garlic["purchase_weight"]["base_quantity"], 9)
        self.assertGreater(basket["checkout_total_known"], 0)
        self.assertIsNone(basket["basket_total"])
        self.assertAlmostEqual(products[ingredients[4]]["purchase_weight"]["base_quantity"], 135.5)
        self.assertIsNone(products[ingredients[6]]["checkout_cost"])

    def test_price_and_package_evidence_does_not_guess_at_promotions_or_units(self):
        self.assertEqual(listing_price("99¢ /lb"), ("$0.99/lb", "weight"))
        self.assertEqual(listing_price("4 for $2"), (None, None))
        self.assertEqual(listing_price("$5.99"), ("$5.99", "package"))
        self.assertEqual(listing_package("Eggs 0.50 Dz", None), "6 count")
        self.assertEqual(listing_package("Milk 64 Fl", None), "64 fl oz")
        self.assertEqual(listing_package("Milk 128 Fl", None), "1 gallon")
        self.assertEqual(listing_package("Pickles 64 Fl", None), "")
