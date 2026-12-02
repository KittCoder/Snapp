from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
from typing import Any
from functools import lru_cache
from pathlib import Path

from ingredient_normalization import (
    normalize_package_text,
    normalize_text,
    normalize_unit,
    parse_ingredient,
    parse_number,
    parse_package_size,
    validate_package_parse,
)
from product_compatibility import (
    LOW,
    NO_SAFE_MATCH,
    SUBSTITUTION_ONLY,
    ProductMatchService,
    RankedCandidate,
    get_product_match_service,
    profile_from_query,
)

_COUNT_EVIDENCE_PATH=Path(__file__).with_name('verified_package_counts.json')
OPTIMIZER_VERSION = "basket-optimizer-v14-audited-household:"+hashlib.sha256(_COUNT_EVIDENCE_PATH.read_bytes()).hexdigest()[:12]


UNKNOWN = "UNKNOWN"

MASS_TO_GRAM = {
    "gram": 1.0,
    "kilogram": 1000.0,
    "ounce": 28.3495,
    "pound": 453.592,
}

VOLUME_TO_MILLILITER = {
    "teaspoon": 236.588 / 48,
    "tablespoon": 236.588 / 16,
    "cup": 236.588,
    "fluid ounce": 29.5735,
    "pint": 473.176,
    "quart": 236.588 * 4,
    "gallon": 236.588 * 16,
    "milliliter": 1.0,
    "liter": 1000.0,
}

COUNT_UNITS = {
    "slice", "leaf", "roll",
    "count",
    "each",
    "egg",
    "onion",
    "carrot",
    "potato",
    "cabbage",
    "pepper",
    "tomato",
    "lemon",
    "avocado",
    "package",
    "can",
    "bunch",
    "clove",
    "stick",
    "head",
    "stalk",
    "pack",
    "jar",
    "tub",
}

COUNT_ALIASES = {
    "slice":"slice", "slices":"slice", "leaf":"leaf", "leaves":"leaf", "roll":"roll", "rolls":"roll",
    "eggs": "egg",
    "egg": "egg",
    "onions": "onion",
    "onion": "onion",
    "carrots": "carrot",
    "carrot": "carrot",
    "potatoes": "potato",
    "potato": "potato",
    "cabbages": "cabbage",
    "cabbage": "cabbage",
    "peppers": "pepper",
    "pepper": "pepper",
    "tomatoes": "tomato",
    "tomato": "tomato",
    "lemons": "lemon",
    "lemon": "lemon",
    "avocados": "avocado",
    "avocado": "avocado",
    "packages": "package",
    "package": "package",
    "pkg": "package",
    "cans": "can",
    "can": "can",
    "bunches": "bunch",
    "bunch": "bunch",
    "cloves": "clove",
    "clove": "clove",
    "sticks": "stick",
    "stick": "stick",
    "heads": "head",
    "head": "head",
    "stalks": "stalk",
    "stalk": "stalk",
    "dozen": "count",
    "ct": "count",
    "count": "count",
    "each": "each",
    "ea": "each",
    "pack": "pack",
    "packs": "pack",
    "jar": "jar",
    "jars": "jar",
    "tub": "tub",
    "tubs": "tub",
}

DENSITY_G_PER_ML = {
    "milk": 1.03,
    "non-fat milk": 1.03,
    "reduced-fat milk": 1.03,
    "whole milk": 1.03,
    "evaporated milk": 1.08,
    "coconut milk": 0.97,
    "water": 1.0,
    "juice": 1.04,
    "pineapple juice": 1.04,
    "tomato juice": 1.04,
    "tomato puree": 1.04,
    "tomato sauce": 1.04,
    "crushed tomatoes": 1.04,
    "pineapple": 1.0,
    "crushed pineapple": 1.0,
    "heavy cream": 0.99,
    "cream": 0.99,
    "olive oil": 0.91,
    "vegetable oil": 0.92,
    "oil": 0.92,
    "vinegar": 1.01,
    "soy sauce": 1.16,
    "hot sauce": 1.03,
    "chili sauce": 1.08,
    "sweet chili sauce": 1.08,
    "honey": 1.42,
    "maple syrup": 1.33,
    "molasses": 1.45,
    "corn syrup": 1.38,
    "butter": 0.96,
    "broth": 1.0,
    "chicken broth": 1.0,
    "vegetable broth": 1.0,
    "beef broth": 1.0,
    "stock": 1.0,
    "chicken stock": 1.0,
    "vegetable stock": 1.0,
    "beef stock": 1.0,
    "baking powder": 0.9,
    "corn flour": 0.52,
    "masa harina": 0.52,
    "corn masa flour": 0.52,
}


@dataclass
class Quantity:
    quantity: float | None
    unit: str | None
    dimension: str | None = None
    base_quantity: float | None = None
    base_unit: str | None = None
    status: str = "known"
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PackageInfo:
    package_quantity: float | None
    package_unit: str | None
    package_count: float = 1.0
    base_quantity: float | None = None
    base_unit: str | None = None
    sold_by_weight: bool = False
    variable_weight: bool = False
    source: str = "unknown"
    confidence: str = "unknown"
    source_text: str | None = None
    eligible_for_optimization: bool = True
    warnings: list[str] = field(default_factory=list)

    item_count: float | None = None
    item_unit: str | None = None
    item_count_source: str | None = None
    store_weight_terms: tuple[float, float, float | None] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PriceInfo:
    checkout_price: float | None
    unit_price: float | None
    price_unit: str | None = None
    deal_quantity: int = 1
    deal_price: float | None = None
    bogo: bool = False
    source: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QuantityCoverage:
    amount_required: Quantity
    package: PackageInfo
    packages_required: float | None
    coverage: float | None
    used: Quantity
    leftover: Quantity
    leftover_percentage: float | None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CostBreakdown:
    checkout_cost: float | None
    effective_ingredient_cost: float | None
    cost_per_base_unit: float | None
    leftover_value: float | None
    waste_value: float | None
    pricing: PriceInfo
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PurchaseEvaluation:
    product_id: str
    product_name: str
    required_quantity: Quantity
    package: PackageInfo
    coverage: QuantityCoverage
    cost: CostBreakdown
    matcher_confidence: str
    matcher_score: float
    compatibility_confidence: str
    compatibility_conflicts: list[dict[str, str]]
    optimization_mode: str
    optimization_score: tuple[Any, ...]
    exclusion_reasons: list[str] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    source_quality_score: float | None = None

    ingredient_query: str = ""
    match_type: str = "NONE"
    match_score: float = 0.0
    quality_tier: str | None = None
    package_price: float | None = None
    effective_cost: float | None = None
    packages_needed: float | None = None
    waste_ratio: float | None = None
    deal_confidence: str = "low"
    deal_score: tuple[Any, ...] = ()
    selection_reason: str = ""
    regular_price: float | None = None
    sale_price: float | None = None
    effective_current_price: float | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["optimization_score"] = list(self.optimization_score)
        return payload


@dataclass
class OptimizedPurchase:
    selected: PurchaseEvaluation | None
    alternatives: list[PurchaseEvaluation]
    rejected: list[PurchaseEvaluation]
    optimization_mode: str
    changed_from_matcher_top1: bool
    explanation: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MatchedIngredient:
    recipe_id: str
    raw_ingredient: str
    normalized_ingredient: str
    product_id: str | None
    product_name: str | None
    match_confidence: str
    required_quantity: Quantity
    coverage: QuantityCoverage | None
    cost: CostBreakdown | None
    optimized_purchase: OptimizedPurchase | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BasketItem:
    product_id: str
    product_name: str
    ingredients: list[str]
    total_required: Quantity
    package: PackageInfo
    packages_required: float | None
    checkout_cost: float | None
    effective_ingredient_cost: float | None
    leftover: Quantity
    leftover_value: float | None
    optimized_purchase: OptimizedPurchase | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RecipeBasket:
    recipes: list[dict[str, Any]]
    matched_ingredients: list[MatchedIngredient]
    shopping_basket: list[BasketItem]
    checkout_cost: float | None
    effective_ingredient_cost: float | None
    warnings: list[str]
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def unit_dimension(unit: str | None) -> str | None:
    unit = normalize_count_unit(unit) or normalize_unit(unit)
    if unit in MASS_TO_GRAM:
        return "mass"
    if unit in VOLUME_TO_MILLILITER:
        return "volume"
    if unit in COUNT_UNITS:
        return "count"
    return None


def normalize_count_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    normalized = normalize_text(unit)
    return COUNT_ALIASES.get(normalized)


def canonical_quantity(quantity: float | None, unit: str | None, ingredient_key: str | None = None) -> Quantity:
    if quantity is None:
        return Quantity(None, unit, status=UNKNOWN, reason="missing quantity")
    if not isinstance(quantity,(int,float)) or not math.isfinite(quantity) or quantity < 0:
        return Quantity(None,unit,status=UNKNOWN,reason="invalid quantity")
    normalized_unit = normalize_count_unit(unit) or normalize_unit(unit)
    if normalized_unit is None and normalize_text(ingredient_key or '') in {'egg','eggs'}:
        normalized_unit='egg'
    if normalized_unit is None:
        return Quantity(quantity, None, status=UNKNOWN, reason="missing unit")
    if normalized_unit == "dozen":
        normalized_unit = "count"
        quantity *= 12
    dimension = unit_dimension(normalized_unit)
    if dimension == "mass":
        return Quantity(quantity, normalized_unit, dimension, quantity * MASS_TO_GRAM[normalized_unit], "gram")
    if dimension == "volume":
        return Quantity(quantity, normalized_unit, dimension, quantity * VOLUME_TO_MILLILITER[normalized_unit], "milliliter")
    if dimension == "count":
        if normalized_unit == "dozen":
            quantity *= 12
        return Quantity(quantity, normalized_unit, dimension, float(quantity), normalized_unit)
    return Quantity(quantity, normalized_unit, status=UNKNOWN, reason="unsupported unit")


def convert_quantity(quantity: Quantity, target_unit: str, ingredient_key: str | None = None) -> Quantity:
    target_unit = normalize_count_unit(target_unit) or normalize_unit(target_unit) or target_unit
    target_dimension = unit_dimension(target_unit)
    if quantity.status == UNKNOWN or quantity.base_quantity is None:
        return Quantity(None, target_unit, target_dimension, status=UNKNOWN, reason=quantity.reason or "unknown source quantity")
    # Discrete portion units can be compared by verified/standard household
    # weights; a leaf is never silently treated as a whole head or package.
    if quantity.dimension=='count' and target_dimension=='mass':
        grams=household_portion_grams(ingredient_key,quantity.base_unit)
        if grams is not None:
            base=quantity.base_quantity*grams
            return Quantity(base/MASS_TO_GRAM[target_unit],target_unit,'mass',base,'gram')
    if quantity.dimension=='count' and target_dimension=='count' and quantity.base_unit!=target_unit and target_unit not in {'each','count'}:
        source=household_portion_grams(ingredient_key,quantity.base_unit);target=household_portion_grams(ingredient_key,target_unit)
        if source is not None and target is not None:
            count=quantity.base_quantity*source/target
            return Quantity(count,target_unit,'count',count,target_unit)
    if target_dimension=='count' and quantity.dimension in {'mass','volume'}:
        grams=household_portion_grams(ingredient_key,target_unit)
        density=density_for_ingredient(ingredient_key) if quantity.dimension=='volume' else None
        mass=quantity.base_quantity if quantity.dimension=='mass' else quantity.base_quantity*density if density else None
        if grams and mass is not None:
            count=mass/grams
            return Quantity(count,target_unit,'count',count,target_unit)
    if quantity.dimension == target_dimension:
        if target_dimension == "mass":
            return Quantity(quantity.base_quantity / MASS_TO_GRAM[target_unit], target_unit, target_dimension, quantity.base_quantity, "gram")
        if target_dimension == "volume":
            return Quantity(quantity.base_quantity / VOLUME_TO_MILLILITER[target_unit], target_unit, target_dimension, quantity.base_quantity, "milliliter")
        if target_dimension == "count" and (quantity.base_unit == target_unit or target_unit in {"count", "each"} and quantity.base_unit not in {"slice","leaf","roll"}):
            return Quantity(quantity.base_quantity, target_unit, target_dimension, quantity.base_quantity, target_unit)
        if target_dimension == "count":
            return Quantity(None, target_unit, target_dimension, status=UNKNOWN, reason="count unit identity differs")
    if quantity.dimension == "volume" and target_dimension == "mass":
        density = density_for_ingredient(ingredient_key)
        if density:
            grams = quantity.base_quantity * density
            return Quantity(grams / MASS_TO_GRAM[target_unit], target_unit, target_dimension, grams, "gram")
    if quantity.dimension == "mass" and target_dimension == "volume":
        density = density_for_ingredient(ingredient_key)
        if density:
            milliliters = quantity.base_quantity / density
            return Quantity(milliliters / VOLUME_TO_MILLILITER[target_unit], target_unit, target_dimension, milliliters, "milliliter")
    return Quantity(None, target_unit, target_dimension, status=UNKNOWN, reason="unsafe conversion")


@lru_cache(maxsize=2048)
def household_portion_grams(ingredient_key,unit):
    """USDA household measures, not arbitrary package or serving guesses.

    SR Legacy #170850 provolone, #170000 onions, #169247 romaine,
    #172232 fresh basil; source portions ship in usda_nutrition_catalog.json.gz.
    """
    if not ingredient_key:return None
    identity=profile_from_query(ingredient_key)[0].ontology
    text=normalize_text(ingredient_key)
    if identity.family=='cheese' and identity.subfamily=='provolone' and unit=='slice':return 28.0
    if identity.family=='produce' and identity.state in (None,'fresh'):
        if (identity.subfamily=='garlic' and unit=='clove'
                and not re.search(r'\b(?:roasted|cooked|dried|powdered)\b',text)):
            return 3.0  # USDA SR Legacy 169230
        # USDA SR Legacy #170457: one cherry tomato weighs 17 g.
        if identity.subfamily=='tomato' and unit=='tomato':
            if identity.variety=='cherry':return 17.0
            if identity.variety in ('roma','plum'):return 62.0
            if identity.variety is None:return 91.0 if re.search(r'\bsmall\b',text) else 182.0 if re.search(r'\blarge\b',text) else 123.0
        if identity.subfamily=='potato' and unit=='potato' and not re.search(r'\b(?:baby|fingerling|cooked|boiled|roasted)\b',text):
            size=re.search(r'\b(small|medium|large)\b',text)
            if size:return {'small':170.0,'medium':213.0,'large':369.0}[size[1]]  # 170026
        if identity.subfamily=='carrot' and unit=='carrot' and not re.search(r'\b(?:baby|cooked|boiled|roasted)\b',text):
            size=re.search(r'\b(small|medium|large)\b',text)
            if size:return {'small':50.0,'medium':61.0,'large':72.0}[size[1]]  # 170393
        if identity.subfamily=='onion' and unit=='onion':
            return 70.0 if re.search(r'\bsmall\b',text) else 150.0 if re.search(r'\blarge\b',text) else 110.0
        if identity.subfamily=='lettuce' and identity.variety=='romaine':
            if unit=='leaf':return 6.0 if re.search(r'\binner\b',text) else 28.0
            if unit=='head':return 626.0
        if identity.subfamily=='basil' and unit=='leaf':return .5
    return None


@lru_cache(maxsize=2048)
def density_for_ingredient(ingredient_key: str | None) -> float | None:
    normalized = normalize_text(ingredient_key or "")
    # Standard cooking estimates, scoped to food identity AND preparation.
    # King Arthur: https://www.kingarthurbaking.com/learn/ingredient-weight-chart
    # USDA SR28 household measures: https://ods.od.nih.gov/pubs/usdandb/Zinc-Food.pdf
    identity=profile_from_query(ingredient_key or '')[0].ontology
    cup=VOLUME_TO_MILLILITER['cup'];tsp=VOLUME_TO_MILLILITER['teaspoon']
    if identity.family=='flour' and identity.subfamily=='all_purpose':return 120/cup
    if identity.family=='cheese' and identity.subfamily=='parmesan' and re.search(r'\bgrated\b',normalized):return 100/cup
    if identity.family=='nuts' and identity.subfamily=='peanut' and re.search(r'\bdry[ -]roasted\b|\broasted peanuts? dry\b',normalized):
        return 146/cup  # USDA SR Legacy 173806
    if identity.family=='breadcrumbs':
        if re.search(r'\bpanko\b',normalized):return 50/cup
        if not re.search(r'\b(?:fresh|soft|moist)\b',normalized):
            if identity.flavor=='seasoned':return 120/cup  # USDA SR Legacy 172806
            if re.search(r'\b(?:dry|dried)\b',normalized):return 108/cup  # 174928
    # USDA SR Legacy household portions in usda_nutrition_catalog.json.gz:
    # prepared mustard #172234: 249 g/cup; sugar #168833: 220 g/packed cup;
    # granulated sugar #169655: 200 g/cup; cornstarch #169698: 128 g/cup.
    if identity.family=='produce' and identity.subfamily=='basil' and identity.state in (None,'fresh'):
        return (42.4 if identity.form=='chopped' else 24)/cup
    if identity.family=='sauce' and identity.subfamily=='pesto':return 248/cup
    if identity.family=='sauce' and identity.subfamily=='mustard':return 249/cup
    if identity.family=='sauce' and identity.subfamily=='ketchup':return 240/cup
    if identity.family=='sugar' and identity.subfamily=='brown':return (145 if 'unpacked' in normalized else 220)/cup
    if identity.family=='sugar' and identity.subfamily=='granulated':return 200/cup
    if identity.family=='starch' and identity.subfamily=='corn':return 128/cup
    if identity.family=='tomato' and identity.subfamily=='paste':return 262/cup
    # USDA SR Legacy #169975 distinguishes shredded (70 g/cup) from
    # chopped (89 g/cup) raw cabbage; cooked/canned forms stay separate.
    if identity.family=='produce' and identity.subfamily=='cabbage':
        if identity.state not in (None,'fresh') or re.search(r'\b(?:cooked|boiled|steamed|sauteed|fried|pickled)\b',normalized):return None
        if identity.form=='shredded':return 70/cup
        if identity.form in ('chopped','diced'):return 89/cup
    # USDA SR Legacy household portions in the bundled FoodData Central data.
    raw_produce = identity.family=='produce' and identity.state in (None,'fresh') and not re.search(
        r'\b(?:cooked|boiled|steamed|roasted|fried|pickled|baby carrots)\b',normalized)
    if raw_produce:
        if identity.subfamily=='ginger' and identity.form in ('grated','minced'):return 2/tsp  # 169231
        if identity.subfamily=='parsley' and identity.form=='chopped':return 60/cup  # 170416
        # Midpoint of King Arthur's 121–150 g/cup for grated or shredded
        # zucchini. Used only as an approximate recipe-to-purchase conversion.
        if identity.subfamily=='zucchini' and identity.form in ('grated','shredded'):
            if not re.search(r'\b(?:squeezed|drained|packed)\b',normalized):
                return 135.5/cup
        if identity.subfamily=='potato' and identity.form=='diced':return 150/cup  # 170026
        if identity.subfamily=='carrot' and identity.form in ('grated','chopped'):
            return (110 if identity.form=='grated' else 128)/cup  # 170393
        if identity.subfamily=='broccoli' and identity.form in ('chopped','diced'):return 88/cup  # 170379
        if identity.subfamily=='chard' and identity.form=='chopped':return 36/cup  # 169991
    if identity.canonical=='leavener:baking_soda':return 4.6/tsp  # 175040
    if identity.canonical=='seasoning:curry_powder':return 2/tsp  # 170924
    if identity.canonical=='seasoning:onion_powder':return 2.4/tsp  # 171327
    if identity.family=='seasoning' and identity.form=='ground':
        grams={'allspice':1.9,'clove':2.1,'nutmeg':2.2,'white_pepper':2.4}.get(identity.subfamily)
        if grams is not None:return grams/tsp  # 171315, 171321, 171326, 170933
    if identity.family=='seasoning':
        # McCormick Culinary crushed red pepper label: 1/4 tsp = 0.5 g.
        # https://www.webstaurantstore.com/documents/nutrition/932631mccormickpepperredcrushedcrushed.pdf
        if identity.subfamily=='red_pepper_flakes':return 2/tsp
        if identity.subfamily=='chili_powder':return 2.7/tsp
        if identity.subfamily=='cinnamon' and not re.search(r'\bwhole|sticks?\b',normalized):return 2.6/tsp
        if identity.subfamily=='garlic_powder':return 3.1/tsp
        if identity.subfamily=='paprika':return 2.3/tsp
        if identity.subfamily=='black_pepper' and not re.search(r'peppercorn|whole',normalized):return 2.3/tsp
        if identity.subfamily=='salt' and not re.search(r'kosher|coarse|flakes?|rock',normalized):return 6/tsp
    if identity.canonical in ('produce:parsley','seasoning:dried_parsley') and re.search(r'\b(?:dried|flakes)\b',normalized):return .5/tsp
    if normalized in DENSITY_G_PER_ML:
        return DENSITY_G_PER_ML[normalized]
    for key, density in DENSITY_G_PER_ML.items():
        if key in normalized:
            return density
    return None


def currency_round(value: float) -> float:
    return float(Decimal(str(round(value,10))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _first_number(text: str) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?(?:\s+\d+/\d+|/\d+)?", text)
    return parse_number(match.group(0)) if match else None


def _parse_package_info(feature: dict[str, Any] | None) -> PackageInfo:
    feature = feature or {}
    warnings: list[str] = list(feature.get("package_parse_warnings") or [])
    terms = feature.get("store_weight_terms")
    if terms:
        return PackageInfo(None, "pound", base_unit="gram", sold_by_weight=True, variable_weight=True,
                           source="store_purchase_terms", confidence="high", store_weight_terms=terms,
                           warnings=["Estimated weight price; actual checkout may vary"])
    confidence = feature.get("package_parse_confidence") or "unknown"
    source_text = feature.get("raw_unit_text") or feature.get("package_size") or feature.get("unit")
    # Older snapshots marked exact qt/pt labels unknown. Repair only that
    # parser failure, preserving source uncertainty and variable-weight vetoes.
    parser_warnings={'package size unavailable','unrecognized or ambiguous source package size; not optimized'}
    if (confidence=='low' and not feature.get('package_quantity') and source_text
            and warnings and set(warnings)<=parser_warnings):
        q,u,base,base_unit=parse_package_size(source_text)
        fixed_confidence,source,fixed_warnings=validate_package_parse(q,u,source_text,feature.get('original_product_name'))
        if fixed_confidence=='high' and q is not None:
            return PackageInfo(q,u,1.0,base,base_unit,source=source or 'structured',confidence='high',source_text=source_text,warnings=fixed_warnings)
    if confidence == "low":
        return PackageInfo(
            feature.get("package_quantity"),
            feature.get("package_unit"),
            1.0,
            feature.get("package_quantity_base"),
            feature.get("base_unit"),
            source=feature.get("package_parse_source") or "structured",
            confidence=confidence,
            source_text=source_text,
            eligible_for_optimization=False,
            warnings=warnings or ["low-confidence package metadata"],
        )
    structured_quantity = feature.get("package_quantity")
    structured_unit = feature.get("package_unit")
    if structured_quantity and structured_unit:
        runtime_confidence, _runtime_source, runtime_warnings = validate_package_parse(
            float(structured_quantity),
            structured_unit,
            source_text,
            feature.get("original_product_name") or feature.get("normalized_name"),
        )
        if runtime_confidence == "low":
            warnings = sorted(set(warnings + runtime_warnings))
            confidence = "low"
        quantity = canonical_quantity(float(structured_quantity), structured_unit)
        if quantity.base_quantity is not None:
            return PackageInfo(
                package_quantity=float(structured_quantity),
                package_unit=structured_unit,
                package_count=1.0,
                base_quantity=quantity.base_quantity,
                base_unit=quantity.base_unit,
                source="structured",
                confidence=confidence if confidence != "unknown" else "high",
                source_text=source_text,
                eligible_for_optimization=confidence != "low",
                warnings=warnings,
            )

    text = normalize_package_text(
        " ".join(
            str(value or "")
            for value in (
                feature.get("package_size"),
                feature.get("unit"),
                feature.get("raw_unit_text"),
                feature.get("original_product_name"),
                feature.get("normalized_name"),
            )
        )
    )
    normalized_source_text = normalize_package_text(source_text or "")
    if normalized_source_text in {"lb", "pound", "per lb", "per pound"}:
        return PackageInfo(
            None,
            "pound",
            1.0,
            None,
            "gram",
            sold_by_weight=True,
            variable_weight=True,
            source="structured",
            confidence="medium",
            source_text=source_text,
            eligible_for_optimization=False,
            warnings=["sold by weight"],
        )
    if not text:
        return PackageInfo(None, None, confidence="none", source_text=source_text, eligible_for_optimization=False, warnings=["missing package size"])
    if re.search(r"\b(sold by weight|variable weight|per pound|per lb|lb avg|average weight|family pack)\b", text):
        return PackageInfo(None, "pound", 1.0, None, "gram", sold_by_weight=True, variable_weight=True, source="name", confidence="low", source_text=source_text or text, eligible_for_optimization=False, warnings=["variable weight package"])
    dozen = re.search(r"\b(?:(\d+(?:\.\d+)?)\s*)?dozen\b", text)
    if dozen:
        count = float(dozen.group(1) or 1) * 12
        return PackageInfo(count, "count", 1.0, count, "count", source="name", confidence="high", source_text=source_text or text)
    multi = re.search(r"\b(?P<count>\d+(?:\.\d+)?)\s*(?:x|ct of|pack of)\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>fl oz|fluid ounce|oz|lb|pound|g|gram|kg|ml|l|liter|ct|count|each|can|pack)\b", text)
    if multi:
        package_count = float(multi.group("count"))
        amount = float(multi.group("amount"))
        unit = normalize_count_unit(multi.group("unit")) or normalize_unit(multi.group("unit"))
        item_quantity = canonical_quantity(amount, unit)
        base_quantity = item_quantity.base_quantity * package_count if item_quantity.base_quantity is not None else None
        return PackageInfo(amount, unit, package_count, round(base_quantity, 3) if base_quantity is not None else None, item_quantity.base_unit, source="name", confidence="high", source_text=source_text or text)
    match = re.search(r"\b(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>fl oz|fluid ounce|oz|lb|pound|g|gram|kg|ml|l|liter|ct|count|each|can|pack|pkg|bunch|clove|stick)\b", text)
    if match:
        amount = float(match.group("amount"))
        unit = normalize_count_unit(match.group("unit")) or normalize_unit(match.group("unit"))
        if unit == "pack":
            unit = "count"
        quantity = canonical_quantity(amount, unit)
        return PackageInfo(amount, unit, 1.0, quantity.base_quantity, quantity.base_unit, source="name", confidence="high", source_text=source_text or text)
    count = _first_number(text)
    if count and re.search(r"\b(eggs?|avocados?|lemons?|onions?|garlic|bunch)\b", text):
        return PackageInfo(count, "count", 1.0, count, "count", source="name", confidence="medium", source_text=source_text or text)
    warnings.append("package size unavailable")
    return PackageInfo(None, None, confidence="none", source_text=source_text or text, eligible_for_optimization=False, warnings=warnings)


@lru_cache(maxsize=1)
def audited_package_counts():
    return json.loads(_COUNT_EVIDENCE_PATH.read_text())


def parse_package_info(feature: dict[str, Any] | None) -> PackageInfo:
    feature=feature or {}
    package=_parse_package_info(feature)
    name=feature.get('original_product_name') or feature.get('normalized_name') or ''
    record=audited_package_counts().get(feature.get('product_id'))
    if record and name==record['product_name'] and normalize_package_text(package.source_text)==normalize_package_text(record['raw_size_text']):
        package.item_count=record['item_count'];package.item_unit=record['item_unit'];package.item_count_source=record['source_url']
    elif package.base_unit in ('count', 'each') and package.base_quantity and re.search(r'\bbunch(?:es)?\b',name,re.I):
        if profile_from_query(name)[0].ontology.family=='produce':
            # A source count measures bunches, not the pieces inside each one.
            if package.base_quantity == 1:
                package.package_unit = package.base_unit = 'bunch'
            else:
                package.eligible_for_optimization = False
                package.warnings.append('ambiguous count on produce bunch')
    elif package.base_unit=='count' and package.base_quantity:
        identity=profile_from_query(name)[0].ontology
        # Count labels are interpreted as slices/rolls only with an explicit
        # purchased noun, never by assuming a mass-only bag contains N items.
        if identity.family in ('cheese','bread') and re.search(r'\bslic(?:es?|ed)\b',name,re.I):package.item_unit='slice'
        elif identity.family=='bread' and re.search(r'\b(?:rolls?|buns?)\b',name,re.I):package.item_unit='roll'
        elif identity.family=='produce' and identity.subfamily=='lettuce' and not re.search(r'hearts?',name,re.I):package.item_unit='head'
        if package.item_unit:package.item_count=package.base_quantity;package.item_count_source=package.source_text
    return package


def parse_price_info(value: Any, feature: dict[str, Any] | None = None) -> PriceInfo:
    if feature and feature.get("sale_price") is not None:
        sale = parse_price_info(feature["sale_price"])
        if sale.checkout_price is not None and math.isfinite(sale.checkout_price) and sale.checkout_price > 0 and not sale.price_unit and sale.deal_quantity == 1:
            return sale
    raw = str(value if value not in (None, "") else (feature or {}).get("price") or "")
    text = raw.replace(",", "")
    if isinstance(value, (int, float)):
        return PriceInfo(round(float(value), 2), round(float(value), 2), source=str(value))
    if re.search(r"\bbuy\s*one\s*get\s*one\b|\bbogo\b", text, flags=re.I):
        price_match = re.search(r"\$(\d+(?:\.\d{1,2})?)", text)
        price = float(price_match.group(1)) if price_match else None
        return PriceInfo(price, price / 2 if price else None, deal_quantity=2, deal_price=price, bogo=True, source=raw, warnings=[] if price else ["BOGO missing base price"])
    multi = re.search(r"\b(\d+)\s+for\s+\$(\d+(?:\.\d{1,2})?)\b", text, flags=re.I)
    if multi:
        count = int(multi.group(1))
        deal_price = float(multi.group(2))
        return PriceInfo(round(deal_price, 2), round(deal_price / count, 4), deal_quantity=count, deal_price=round(deal_price, 2), source=raw)
    per = re.search(r"\$(\d+(?:\.\d{1,2})?)\s*(?:/|\bper\b)\s*(lb|pound|oz|ounce|kg|g|gram)", text, flags=re.I)
    if per:
        unit = normalize_unit(per.group(2))
        return PriceInfo(None, round(float(per.group(1)), 4), unit, source=raw)
    match = re.search(r"\$(\d+(?:\.\d{1,2})?)", text)
    if match:
        unit_text = normalize_package_text(str((feature or {}).get("raw_unit_text") or (feature or {}).get("unit") or ""))
        if unit_text in {"lb", "pound", "per lb", "per pound"}:
            return PriceInfo(None, round(float(match.group(1)), 4), "pound", source=raw)
        price = round(float(match.group(1)), 2)
        return PriceInfo(price, price, source=raw)
    return PriceInfo(None, None, source=raw, warnings=["price unavailable"])


def _checkout_cost_for_packages(packages_required: float | None, price: PriceInfo) -> float | None:
    if packages_required is None:
        return None
    if price.price_unit:
        return None
    if price.deal_price is not None and price.deal_quantity > 1:
        deal_groups = math.ceil(packages_required / price.deal_quantity)
        return currency_round(deal_groups * price.deal_price)
    if price.checkout_price is None:
        return None
    return currency_round(math.ceil(packages_required) * price.checkout_price)


def calculate_coverage(required: Quantity, package: PackageInfo, ingredient_key: str | None = None) -> QuantityCoverage:
    warnings = list(package.warnings)
    if required.status == UNKNOWN or required.base_quantity is None:
        warnings.append("unknown required quantity")
        return QuantityCoverage(required, package, None, None, required, Quantity(None, required.unit, status=UNKNOWN), None, warnings)
    if package.sold_by_weight or package.variable_weight:
        purchase_amount = required.base_quantity
        used = required
        if package.package_unit:
            converted = convert_quantity(required, package.package_unit, ingredient_key)
            if converted.quantity is not None:
                purchase_amount = converted.quantity
                used = converted
                if required.dimension!=converted.dimension:
                    warnings.append('recipe quantities converted using standard household measures' if required.dimension=='count' else 'recipe volume converted using standard ingredient weight')
            else:
                warnings.append('unknown conversions')
                return QuantityCoverage(required,package,None,None,converted,Quantity(None,required.unit,status=UNKNOWN),None,warnings)
        if package.store_weight_terms:
            minimum, increment, maximum = package.store_weight_terms
            floor, step = Decimal(str(minimum)), Decimal(str(increment))
            needed = Decimal(str(round(purchase_amount, 9)))
            steps = (max(Decimal(0), needed - floor) / step).to_integral_value(rounding=ROUND_CEILING)
            purchase_amount = float(floor + steps * step)
            if maximum is not None and purchase_amount > maximum:
                warnings.append("required weight exceeds the store order limit")
                return QuantityCoverage(required, package, None, None, used,
                                        Quantity(None, package.package_unit, status=UNKNOWN), None, warnings)
        return QuantityCoverage(required, package, purchase_amount, 1.0, used, Quantity(0, required.unit, required.dimension, 0, required.base_unit), 0.0, warnings)
    if not package.eligible_for_optimization:
        warnings.append("package metadata excluded from optimization")
        return QuantityCoverage(required, package, None, None, required, Quantity(None, required.unit, status=UNKNOWN, reason="low-confidence package metadata"), None, warnings)
    if package.base_quantity is None or package.base_unit is None:
        warnings.append("insufficient package size")
        return QuantityCoverage(required, package, None, None, required, Quantity(None, required.unit, status=UNKNOWN), None, warnings)
    comparable_required = required
    if package.item_count and package.item_unit and (required.dimension=='count' or package.base_unit=='count'):
        portions=convert_quantity(required,package.item_unit,ingredient_key)
        if portions.base_quantity is not None:
            base=portions.base_quantity/package.item_count*package.base_quantity
            comparable_required=Quantity(base,package.base_unit,unit_dimension(package.base_unit),base,package.base_unit)
        else:comparable_required=portions
    elif required.base_unit != package.base_unit:
        comparable_required = convert_quantity(required, package.base_unit, ingredient_key)
    if comparable_required.base_quantity is None:
        warnings.append("unknown conversions")
        return QuantityCoverage(required, package, None, None, required, Quantity(None, package.package_unit, status=UNKNOWN, reason="unsafe conversion"), None, warnings)
    if required.dimension=='volume' and comparable_required.dimension=='mass':
        warnings.append('recipe volume converted using standard ingredient weight')
    elif required.dimension=='count' and (comparable_required.dimension=='mass' or comparable_required.base_unit!=required.base_unit) and not (package.item_count and package.item_unit==required.base_unit):
        warnings.append('recipe quantities converted using standard household measures')
    ratio=comparable_required.base_quantity/package.base_quantity
    # Source catalogs and unit constants round equivalent package sizes.
    # Tolerate sub-milligram source rounding, never a real extra portion.
    nearest=round(ratio)
    if nearest>0 and math.isclose(comparable_required.base_quantity,nearest*package.base_quantity,rel_tol=1e-6,abs_tol=1e-6):ratio=float(nearest)
    packages_required = max(0, math.ceil(ratio))
    purchased_base = packages_required * package.base_quantity
    leftover_base = round(max(0.0, purchased_base - comparable_required.base_quantity), 3)
    used = comparable_required
    if package.package_unit:
        converted_used = convert_quantity(comparable_required, package.package_unit, ingredient_key)
        if converted_used.status != UNKNOWN:
            used = converted_used
    leftover = Quantity(None, package.package_unit, unit_dimension(package.package_unit), leftover_base, package.base_unit)
    if package.package_unit and package.base_unit:
        leftover = convert_quantity(Quantity(leftover_base, package.base_unit, unit_dimension(package.base_unit), leftover_base, package.base_unit), package.package_unit, ingredient_key)
        if leftover.status == UNKNOWN:
            leftover = Quantity(None, package.package_unit, unit_dimension(package.package_unit), leftover_base, package.base_unit)
    coverage = 1.0 if purchased_base >= comparable_required.base_quantity else purchased_base / comparable_required.base_quantity
    leftover_percentage = leftover_base / purchased_base if purchased_base else None
    if packages_required > 1:
        warnings.append("multiple packages required")
    return QuantityCoverage(required, package, packages_required, round(coverage, 4), used, leftover, round(leftover_percentage, 4) if leftover_percentage is not None else None, warnings)


def calculate_cost(coverage: QuantityCoverage, price: PriceInfo) -> CostBreakdown:
    warnings = list(price.warnings) + list(coverage.warnings)
    if coverage.package.sold_by_weight and price.unit_price is not None:
        required = coverage.used
        if price.price_unit and required.base_quantity is not None:
            converted = convert_quantity(required, price.price_unit)
            if converted.quantity is not None:
                if coverage.package.store_weight_terms:
                    if coverage.packages_required is None:
                        return CostBreakdown(None, None, None, None, None, price, warnings)
                    checkout = currency_round(coverage.packages_required * price.unit_price)
                    used_cost = currency_round(converted.quantity * price.unit_price)
                    return CostBreakdown(checkout, used_cost, round(price.unit_price, 4), 0.0,
                                         currency_round(checkout - used_cost), price, warnings)
                checkout = currency_round(converted.quantity * price.unit_price)
                return CostBreakdown(checkout, checkout, round(price.unit_price, 4), 0.0, 0.0, price, warnings)
        warnings.append("unknown conversions")
        return CostBreakdown(None, None, None, None, None, price, warnings)
    if coverage.package.sold_by_weight or coverage.package.variable_weight:
        warnings.append("variable weight price unavailable")
        return CostBreakdown(None, None, None, None, None, price, warnings)
    checkout = _checkout_cost_for_packages(coverage.packages_required, price)
    cost_per_base = None
    effective = None
    leftover_value = None
    if checkout is not None and coverage.package.base_quantity and coverage.packages_required:
        purchased_base = coverage.package.base_quantity * math.ceil(coverage.packages_required)
        cost_per_base = checkout / purchased_base if purchased_base else None
        if coverage.used.base_quantity is not None and cost_per_base is not None:
            effective = currency_round(coverage.used.base_quantity * cost_per_base)
        if coverage.leftover.base_quantity is not None and cost_per_base is not None:
            leftover_value = currency_round(coverage.leftover.base_quantity * cost_per_base)
    return CostBreakdown(checkout, effective, round(cost_per_base, 6) if cost_per_base is not None else None, leftover_value, leftover_value, price, warnings)


def confidence_rank(value: str) -> int:
    return {
        "exact": 5,
        "high": 4,
        "medium": 3,
        "low": 2,
        SUBSTITUTION_ONLY: 1,
        NO_SAFE_MATCH: 0,
    }.get(value, 0)


def ingredient_aggregation_signature(ingredient_text: str) -> tuple[str, dict[str, Any]]:
    signature, parsed = _ingredient_aggregation_signature(ingredient_text)
    return signature, copy.deepcopy(parsed)


@lru_cache(maxsize=4096)
def _ingredient_aggregation_signature(ingredient_text: str) -> tuple[str, dict[str, Any]]:
    profile, parsed = profile_from_query(ingredient_text)
    parts = [
        profile.family or profile.canonical or normalize_text(parsed.get("canonical_name") or ingredient_text),
        profile.canonical or "",
        profile.freshness or "",
        profile.fat_level or "",
        profile.fat_percent or "",
        profile.salted_status or "",
        profile.sweetened_status or "",
        profile.dairy_type or "",
        profile.milk_kind or "",
        profile.flour_type or "",
        profile.tomato_type or "",
        profile.broth_type or "",
        profile.broth_species or "",
        profile.soup_type or "",
        profile.produce_type or "",
        profile.meat_species or "",
        profile.meat_cut or "",
        profile.flavor or "",
        ",".join(sorted(profile.dietary_requirements)),
    ]
    # Legacy profiles omit some ontology dimensions (vinegar subtype/oil grade).
    identity = profile.ontology.to_dict()
    for key in ("normalized_text", "evidence"):
        identity.pop(key, None)
    parts.append(json.dumps(identity, sort_keys=True))
    return "|".join(parts), parsed


def coverage_for_ranked_product(required: Quantity, package: PackageInfo,
                                ingredient_key: str, ranked: RankedCandidate) -> QuantityCoverage:
    # A measured whole-potato or whole-carrot count cannot price a bag
    # of sliced, cooked, frozen or baby produce by weight.
    coverage_key = ingredient_key
    if (required.base_unit in ('carrot','potato') and package.base_unit=='gram'
            and (ranked.ontology.get('form') not in (None,'whole')
                 or ranked.ontology.get('state') not in (None,'fresh')
                 or ranked.ontology.get('prepared') not in (None,'raw')
                 or re.search(r'\b(?:baby|fingerling|petite|mini)\b', ranked.product_name,re.I))):
        coverage_key = None
    if (required.dimension == "volume" and package.base_unit == "gram"
            and ranked.ontology.get("family") == "rice" and ranked.ontology.get("subfamily") == "brown"
            and re.search(r"\b(?:hot|cooked)\b", ingredient_key, re.I)
            and not re.search(r"\b(?:un\s*cooked|dry|raw)\b", ingredient_key, re.I)
            and re.fullmatch(r"Tasty Bite Brown Rice, Organic - 8\.8 Ounces", ranked.product_name, re.I)):
        # Fully cooked pouch: https://www.tastybite.com/products/organic-brown-rice
        # USDA SR Legacy 169704 gives 202 g per cup of cooked brown rice.
        mass = canonical_quantity(required.base_quantity * 202 / VOLUME_TO_MILLILITER['cup'], 'gram')
        result = calculate_coverage(mass, package, coverage_key)
        result.required = required
        result.warnings.append("recipe volume converted using standard ingredient weight")
        return result
    return calculate_coverage(required, package, coverage_key)


def candidate_purchase_evaluation(
    ranked: RankedCandidate,
    feature: dict[str, Any],
    required: Quantity,
    ingredient_key: str,
    optimization_mode: str,
    top1_product_id: str | None = None,
    allow_substitutions: bool = False,
) -> PurchaseEvaluation:
    package = parse_package_info(feature)
    coverage = coverage_for_ranked_product(required, package, ingredient_key, ranked)
    price = parse_price_info(feature.get("raw_price") or feature.get("price"), feature)
    cost = calculate_cost(coverage, price)
    exclusion_reasons = []
    if ranked.conflicts and any(conflict.get("classification") == "hard_reject" for conflict in ranked.conflicts):
        exclusion_reasons.append("hard compatibility conflict")
    if ranked.confidence in {LOW, NO_SAFE_MATCH} or (ranked.confidence == SUBSTITUTION_ONLY and not allow_substitutions):
        exclusion_reasons.append("below minimum compatibility confidence")
    if feature.get("eligible_for_retrieval") is False:
        exclusion_reasons.append("not eligible for retrieval")
    if feature.get("source_quality_score") is not None and feature.get("source_quality_score") < 35:
        exclusion_reasons.append("insufficient source quality")
    from deal_optimizer import quality_tier
    match_score = ranked.final_score
    match_type = ranked.match_type.upper()
    # Legacy adapters lack a typed identity; only their explicitly safe confidence
    # may enter the equivalent pool. Real matcher NONE decisions remain excluded.
    if match_type == "NONE" and not ranked.ontology and ranked.confidence not in {LOW, NO_SAFE_MATCH, SUBSTITUTION_ONLY}:
        match_type = "EQUIVALENT"
    tier = quality_tier(match_score)
    if match_type == "SUBSTITUTE" and allow_substitutions and math.isfinite(match_score) and match_score >= .65:
        tier = "S"
    if match_type == "NONE" or tier is None:
        exclusion_reasons.append("below match quality floor or no identity match")
    if match_type == "SUBSTITUTE" and not allow_substitutions:
        exclusion_reasons.append("substitution mode disabled")
    waste = coverage.leftover_percentage if coverage.leftover_percentage is not None else 1.0
    checkout = cost.checkout_cost if cost.checkout_cost is not None else float("inf")
    score = ()  # Assigned by the constrained deal layer below.
    evaluation = PurchaseEvaluation(
        ranked.product_id,
        ranked.product_name,
        required,
        package,
        coverage,
        cost,
        ranked.confidence,
        ranked.final_score,
        ranked.confidence,
        ranked.conflicts,
        optimization_mode,
        score,
        sorted(set(exclusion_reasons)),
        ranked.reason_codes,
        feature.get("source_quality_score"),
    )

    evaluation.ingredient_query = ingredient_key
    evaluation.match_type = match_type
    evaluation.match_score = match_score
    evaluation.quality_tier = tier
    evaluation.package_price = price.checkout_price
    evaluation.effective_current_price = price.checkout_price
    evaluation.regular_price = parse_price_info(feature.get("regular_price") or feature.get("price")).checkout_price
    evaluation.sale_price = parse_price_info(feature.get("sale_price")).checkout_price
    evaluation.effective_cost = cost.checkout_cost
    evaluation.packages_needed = coverage.packages_required
    evaluation.waste_ratio = coverage.leftover_percentage
    evaluation.deal_confidence = "high" if cost.checkout_cost is not None and coverage.coverage == 1 and (package.eligible_for_optimization or package.sold_by_weight) else "low"
    evaluation.deal_score = ({"A": 0, "B": 1, "C": 2, "S": 3}.get(tier, 4),
                             {"EXACT": 0, "EQUIVALENT": 1, "SUBSTITUTE": 2}.get(match_type, 3), checkout, waste, -match_score)
    evaluation.optimization_score = evaluation.deal_score
    return evaluation


def recipe_ingredients(recipe: Any, recipe_index: int = 0) -> tuple[str, list[str]]:
    from recipe_ingredient_adapter import canonical_recipe_ingredients

    recipe_id = str(recipe.get("id") or recipe.get("name") or f"recipe-{recipe_index + 1}") if isinstance(recipe, dict) else f"recipe-{recipe_index + 1}"
    canonical = canonical_recipe_ingredients(recipe)
    # Keep raw text rows stable for plain-text recipes; structured labels use the
    # adapter's identity-preserving matcher text instead of dict repr strings.
    return recipe_id, [item.raw_text if item.source_schema == "raw_text_line" and item.package_quantity is None else item.matcher_text for item in canonical]


class BasketBuilder:
    def __init__(self, match_service: ProductMatchService | None = None):
        self.match_service = match_service or get_product_match_service()
        self._package_cache: dict[str, PackageInfo] = {}
        self._basket_cache: dict[str, RecipeBasket] = {}

    def clear_caches(self) -> None:
        self._package_cache.clear()
        self._basket_cache.clear()

    def build_recipe_basket(
        self,
        recipe: Any,
        optimization_mode: str = "balanced",
        use_semantic: bool = True,
    ) -> RecipeBasket:
        return self.build_multi_recipe_basket([recipe], optimization_mode=optimization_mode, use_semantic=use_semantic)

    def build_multi_recipe_basket(
        self,
        recipes: list[Any],
        optimization_mode: str = "balanced",
        use_semantic: bool = True,
        matched_results: list | None = None,
    ) -> RecipeBasket:
        started = time.perf_counter()
        cache_key = self._basket_cache_key(recipes, optimization_mode, use_semantic=use_semantic)
        cached = self._basket_cache.get(cache_key)
        if cached is not None:
            result = copy.deepcopy(cached)
            result.latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return result
        matched: list[MatchedIngredient] = []
        aggregate: dict[str, dict[str, Any]] = {}
        warnings: list[str] = []
        recipe_refs = []
        prepared_recipes: list[tuple[int, str, list[str]]] = []
        all_ingredients: list[str] = []
        for recipe_index, recipe in enumerate(recipes):
            recipe_id, ingredients = recipe_ingredients(recipe, recipe_index)
            recipe_refs.append({"recipe_id": recipe_id, "ingredient_count": len(ingredients)})
            prepared_recipes.append((recipe_index, recipe_id, ingredients))
            all_ingredients.extend(ingredients)
        if matched_results is not None:
            if len(matched_results) != len(all_ingredients):
                raise ValueError('One precomputed match is required per ingredient')
            all_results = matched_results
        else:
            try:
                all_results = self.match_service.match_recipe_ingredients(
                    all_ingredients,
                    limit=15,
                    use_semantic=use_semantic,
                )
            except TypeError as exc:
                if "use_semantic" not in str(exc):
                    raise
                all_results = self.match_service.match_recipe_ingredients(all_ingredients, limit=15)
        result_offset = 0
        for _recipe_index, recipe_id, ingredients in prepared_recipes:
            results = all_results[result_offset : result_offset + len(ingredients)]
            result_offset += len(ingredients)
            for raw, result in zip(ingredients, results):
                parsed = parse_ingredient(raw)
                required = canonical_quantity(parsed.quantity, parsed.unit, parsed.canonical_name)
                signature, _signature_parsed = ingredient_aggregation_signature(raw)
                item_warnings = []
                if required.status == UNKNOWN:
                    item_warnings.append(required.reason or "unknown required quantity")
                if result.confidence in {LOW, NO_SAFE_MATCH, SUBSTITUTION_ONLY}:
                    item_warnings.append("low-confidence match" if result.confidence == LOW else result.confidence)
                if result.substitution_candidates and not result.selected_match:
                    item_warnings.append("substitution available only")
                if not result.selected_match:
                    warnings.extend(item_warnings or ["missing products"])
                    matched.append(MatchedIngredient(recipe_id, raw, parsed.canonical_name, None, None, result.confidence, required, None, None, None, item_warnings or ["missing products"]))
                    continue
                feature = self.match_service.feature_by_id.get(result.selected_match.product_id, {})
                package = self._package_for_feature(result.selected_match.product_id, feature)
                coverage = calculate_coverage(required, package, raw)
                price = parse_price_info(feature.get("raw_price") or feature.get("price"), feature)
                cost = calculate_cost(coverage, price)
                item_warnings.extend(coverage.warnings)
                item_warnings.extend(cost.warnings)
                product_id = result.selected_match.product_id
                matched.append(
                    MatchedIngredient(
                        recipe_id,
                        raw,
                        parsed.canonical_name,
                        product_id,
                        result.selected_match.product_name,
                        result.confidence,
                        required,
                        coverage,
                        cost,
                        None,
                        sorted(set(item_warnings)),
                    )
                )
                if required.base_quantity is not None:
                    aggregate_key=signature
                    aggregate_required=required
                    existing=aggregate.get(aggregate_key)
                    if existing and existing["base_unit"] != required.base_unit:
                        converted=convert_quantity(required,existing["base_unit"],raw)
                        if converted.base_quantity is not None:
                            aggregate_required=converted
                        else:
                            # Unknown conversions remain separate purchases;
                            # neither amount can disappear from the basket.
                            aggregate_key=signature+"|quantity-unit:"+str(required.base_unit)
                    bucket = aggregate.setdefault(
                        aggregate_key,
                        {
                            "signature": signature,
                            "feature": feature,
                            "product_name": result.selected_match.product_name,
                            "top1_product_id": product_id,
                            "top1_ranked": result.selected_match,
                            "ranked_candidates": [result.selected_match] + result.compatible_alternatives,
                            "rejected_candidates": result.rejected_candidates,
                            "ingredients": [],
                            "matched_indexes": [],
                            "required_base": 0.0,
                            "base_unit": required.base_unit,
                            "dimension": required.dimension,
                            "unit": required.unit,
                            "ingredient_key": raw,
                            "warnings": [],
                        },
                    )
                    if bucket["base_unit"] == aggregate_required.base_unit:
                        bucket["required_base"] += aggregate_required.base_quantity
                        bucket["ingredients"].append(raw)
                        bucket["matched_indexes"].append(len(matched) - 1)
                        existing_ids = {candidate.product_id for candidate in bucket["ranked_candidates"]}
                        for candidate in [result.selected_match] + result.compatible_alternatives:
                            if candidate.product_id not in existing_ids:
                                bucket["ranked_candidates"].append(candidate)
                                existing_ids.add(candidate.product_id)
                        for candidate in result.rejected_candidates:
                            if candidate.product_id not in existing_ids:
                                bucket["rejected_candidates"].append(candidate)
                                existing_ids.add(candidate.product_id)
                    else:
                        bucket["warnings"].append("unknown conversions")
                else:
                    warnings.append("unknown required quantity")
        basket_items = []
        for signature, data in aggregate.items():
            item = self._basket_item(signature, data, optimization_mode)
            basket_items.append(item)
            if item.optimized_purchase:
                for index in data.get("matched_indexes", []):
                    matched[index].product_id = item.product_id
                    matched[index].product_name = item.product_name
                    matched[index].coverage = item.optimized_purchase.selected.coverage if item.optimized_purchase.selected else matched[index].coverage
                    matched[index].cost = item.optimized_purchase.selected.cost if item.optimized_purchase.selected else matched[index].cost
                    matched[index].optimized_purchase = item.optimized_purchase
        checkout_values = [item.checkout_cost for item in basket_items if item.checkout_cost is not None]
        effective_values = [item.effective_ingredient_cost for item in basket_items if item.effective_ingredient_cost is not None]
        if len(checkout_values) != len(basket_items):
            warnings.append("some checkout costs unavailable")
        all_warnings = sorted(set(warnings + [warning for item in basket_items for warning in item.warnings]))
        result = RecipeBasket(
            recipe_refs,
            matched,
            basket_items,
            round(sum(checkout_values), 2) if checkout_values else None,
            round(sum(effective_values), 2) if effective_values else None,
            all_warnings,
            round((time.perf_counter() - started) * 1000, 2),
        )
        self._basket_cache[cache_key] = copy.deepcopy(result)
        if len(self._basket_cache) > 128:
            self._basket_cache.pop(next(iter(self._basket_cache)))
        return result

    def _basket_cache_key(self, recipes: list[Any], optimization_mode: str, use_semantic: bool = True) -> str:
        payload = json.dumps(recipes, sort_keys=True, default=str, separators=(",", ":"))
        version = "|".join(
            [
                OPTIMIZER_VERSION,
                optimization_mode,
                "semantic" if use_semantic else "lexical",
                self.match_service.product_index_version() or "no-index",
                self.match_service.overrides.version,
            ]
        )
        return hashlib.sha256(f"{version}|{payload}".encode("utf-8")).hexdigest()

    def _package_for_feature(self, product_id: str, feature: dict[str, Any]) -> PackageInfo:
        cached = self._package_cache.get(product_id)
        if cached is None:
            cached = parse_package_info(feature)
            self._package_cache[product_id] = cached
        return cached

    def optimize_ingredient_purchase(
        self,
        required: Quantity,
        ingredient_key: str,
        ranked_candidates: list[RankedCandidate],
        optimization_mode: str = "balanced",
        top1_product_id: str | None = None,
        rejected_candidates: list[RankedCandidate] | None = None,
    ) -> OptimizedPurchase:
        evaluations: list[PurchaseEvaluation] = []
        rejected: list[PurchaseEvaluation] = []
        seen = set()
        for ranked in ranked_candidates:
            if ranked.product_id in seen:
                continue
            seen.add(ranked.product_id)
            feature = self.match_service.feature_by_id.get(ranked.product_id, {})
            if not feature:
                continue
            evaluation = candidate_purchase_evaluation(ranked, feature, required, ingredient_key, optimization_mode, top1_product_id, getattr(self.match_service, "match_mode", "exact") == "substitute")
            if evaluation.exclusion_reasons:
                rejected.append(evaluation)
            else:
                evaluations.append(evaluation)
        for ranked in rejected_candidates or []:
            if ranked.product_id in seen:
                continue
            seen.add(ranked.product_id)
            feature = self.match_service.feature_by_id.get(ranked.product_id, {})
            if not feature:
                continue
            evaluation = candidate_purchase_evaluation(ranked, feature, required, ingredient_key, optimization_mode, top1_product_id, getattr(self.match_service, "match_mode", "exact") == "substitute")
            if not evaluation.exclusion_reasons:
                evaluation.exclusion_reasons.append("not compatible with ingredient requirements")
            rejected.append(evaluation)
        from deal_optimizer import DealOptimizer
        viable = sorted(evaluations, key=lambda item: item.optimization_score)
        selected, explanation = DealOptimizer().select(viable, top1_product_id, optimization_mode)
        changed = bool(selected and selected.product_id != top1_product_id)
        if selected:
            selected.selection_reason = explanation
        alternatives = [item for item in viable if not selected or item.product_id != selected.product_id]
        warnings = sorted(set(w for item in evaluations + rejected for w in item.coverage.warnings + item.cost.warnings))
        return OptimizedPurchase(selected, alternatives, rejected, optimization_mode, changed, explanation, warnings)

    def _basket_item(self, signature: str, data: dict[str, Any], optimization_mode: str) -> BasketItem:
        required = Quantity(
            data["required_base"],
            data["base_unit"],
            unit_dimension(data["base_unit"]),
            data["required_base"],
            data["base_unit"],
        )
        optimized = self.optimize_ingredient_purchase(
            required,
            data.get("ingredient_key") or signature,
            data.get("ranked_candidates") or [data["top1_ranked"]],
            optimization_mode,
            data.get("top1_product_id"),
            data.get("rejected_candidates") or [],
        )
        selected = optimized.selected
        if selected:
            product_id = selected.product_id
            product_name = selected.product_name
            package = selected.package
            coverage = selected.coverage
            cost = selected.cost
        else:
            product_id = data["top1_product_id"]
            product_name = data["product_name"]
            package = self._package_for_feature(product_id, data["feature"])
            coverage = coverage_for_ranked_product(required, package, data.get("ingredient_key") or signature,
                                                   data["top1_ranked"])
            price = parse_price_info(data["feature"].get("raw_price") or data["feature"].get("price"), data["feature"])
            cost = calculate_cost(coverage, price)
        return BasketItem(
            product_id,
            product_name,
            data["ingredients"],
            required,
            package,
            coverage.packages_required,
            cost.checkout_cost,
            cost.effective_ingredient_cost,
            coverage.leftover,
            cost.leftover_value,
            optimized,
            sorted(set(data["warnings"] + coverage.warnings + cost.warnings)),
        )


_basket_builder_singleton: BasketBuilder | None = None


def get_basket_builder() -> BasketBuilder:
    global _basket_builder_singleton
    if _basket_builder_singleton is None:
        _basket_builder_singleton = BasketBuilder()
    return _basket_builder_singleton


def build_recipe_basket(recipe: Any, optimization_mode: str = "balanced", use_semantic: bool = True) -> RecipeBasket:
    return get_basket_builder().build_recipe_basket(recipe, optimization_mode=optimization_mode, use_semantic=use_semantic)


def build_multi_recipe_basket(
    recipes: list[Any],
    optimization_mode: str = "balanced",
    use_semantic: bool = True,
) -> RecipeBasket:
    return get_basket_builder().build_multi_recipe_basket(recipes, optimization_mode=optimization_mode, use_semantic=use_semantic)
