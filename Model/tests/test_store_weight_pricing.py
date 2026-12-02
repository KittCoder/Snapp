import unittest

from basket_quantity import calculate_cost, calculate_coverage, canonical_quantity, parse_package_info, parse_price_info
from store_catalogs import ROOT
from store_comparison import BasketComparison
from store_weight_pricing import with_store_weight_terms


class StoreWeightPricingTests(unittest.TestCase):
    def test_rounds_up_from_minimum_and_respects_maximum(self):
        feature = {"raw_price": "$4.00/lb", "package_parse_confidence": "low",
                   "package_parse_warnings": ["package size unavailable"]}
        row = {"retailer": "ctown", "price_basis": "weight",
               "source_metadata": {"product_pricing_type": "pound", "unit_of_measurement": "per lb",
                                   "minimum_quantity": 0.55, "quantity_increment": 0.25,
                                   "maximum_quantity": 2.0}}
        actual = with_store_weight_terms(feature, row)
        package = parse_package_info(actual)
        price = parse_price_info(feature["raw_price"])
        for needed, ordered, subtotal in [(0.3, 0.55, 2.2), (0.8, 0.8, 3.2), (0.81, 1.05, 4.2)]:
            with self.subTest(needed=needed):
                coverage = calculate_coverage(canonical_quantity(needed, "pound"), package)
                self.assertEqual(coverage.packages_required, ordered)
                self.assertEqual(calculate_cost(coverage, price).checkout_cost, subtotal)
        coverage = calculate_coverage(canonical_quantity(1.9, "pound"), package)
        self.assertIsNone(calculate_cost(coverage, price).checkout_cost)
        self.assertNotIn("store_weight_terms", with_store_weight_terms({**feature, "raw_price": "$4.00"}, row))

    @unittest.skipUnless((ROOT / "data/store_scrapes/ctown/normalized/PS41_311.json").exists(),
                         "Optional physical-store snapshot unavailable")
    def test_graham_avenue_recipe_prices_four_lines_and_abstains_on_sherry(self):
        lines = [
            "2 teaspoon sherry", "1 pound chicken breasts, cut into 1/2-inch pieces",
            "2 teaspoon gingerroot fresh grated", "0.25 cup roasted peanuts dry, unsalted chopped",
            "1.33333 cup hot brown rice",
        ]
        engine = BasketComparison()
        store, = engine.compare([{"ingredients": lines}], ["ctown:PS41_311"])["stores"]
        self.assertEqual([row["ingredients"][0] for row in store["unknown_cost_items"]], [lines[0]])
        self.assertEqual([row["checkout_cost"] for row in store["product_selections"]], [2.79, 0.98, 5.92, 8.94])
        self.assertEqual(store["product_selections"][1]["purchase_weight"]["quantity"], 0.25)
        self.assertFalse(store["complete"])
