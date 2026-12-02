"""Purchase filtering and quantity-aware pantry coverage shared across SNAPP."""
import json
import math
import re


def normalize_cuisine_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def should_buy_recipe_ingredient(ingredient):
    ingredient_texts = [
        normalize_cuisine_text(str(ingredient.get(key) or ""))
        for key in ("name", "measure", "display", "original")
    ]
    text = normalize_cuisine_text(" ".join(value for value in ingredient_texts if value))
    if not text:
        return False
    quantity_prefix = r"(?:\d+(?:\.\d+)?|\d+\s+\d+/\d+|\d+/\d+)?\s*(?:cups?|tablespoons?|tbsp|teaspoons?|tsp|pounds?|lbs?|ounces?|oz|grams?|g|kilograms?|kg|cloves?|cans?)?\s*"
    prep_only = rf"^{quantity_prefix}(?:very\s+)?(?:thinly\s+|finely\s+|roughly\s+|coarsely\s+)?(?:sliced|diced|minced|chopped|shredded|julienned|grated|crushed)$"
    no_buy_patterns = (
        prep_only,
        r"\bwater\b",
        r"\bboiling water\b",
        r"\bwarm water\b",
        r"\bcold water\b",
        r"\bas desired\b",
        r"\bto taste\b",
    )
    if any(value and re.search(prep_only, value) for value in ingredient_texts):
        return False
    return not any(re.search(pattern, text) for pattern in no_buy_patterns)


SPICE_PANTRY_TERMS = {
    "salt",
    "black pepper",
    "paprika",
    "smoked paprika",
    "cayenne pepper",
    "crushed red pepper flakes",
    "chili powder",
    "ground cumin",
    "ground coriander",
    "ground cinnamon",
    "ground ginger",
    "ground nutmeg",
    "ground cloves",
    "allspice",
    "turmeric",
    "dried oregano",
    "dried basil",
    "dried thyme",
    "dried rosemary",
    "dried sage",
    "dried parsley",
    "dill weed",
    "bay leaves",
    "Italian seasoning",
    "herbes de Provence",
    "poultry seasoning",
    "celery seed",
    "mustard powder",
    "garlic powder",
    "onion powder",
}

SPICE_PANTRY_ALIASES = {
    "pepper": "black pepper",
    "cayenne": "cayenne pepper",
    "red pepper flakes": "crushed red pepper flakes",
    "crushed red pepper": "crushed red pepper flakes",
    "cumin": "ground cumin",
    "coriander": "ground coriander",
    "cinnamon": "ground cinnamon",
    "ginger": "ground ginger",
    "nutmeg": "ground nutmeg",
    "cloves": "ground cloves",
    "oregano": "dried oregano",
    "basil": "dried basil",
    "thyme": "dried thyme",
    "rosemary": "dried rosemary",
    "sage": "dried sage",
    "parsley": "dried parsley",
    "dill": "dill weed",
    "bay leaf": "bay leaves",
    "italian seasoning": "Italian seasoning",
    "herbs de provence": "herbes de Provence",
    "herbes de provence": "herbes de Provence",
    "mustard": "mustard powder",
    "dry mustard": "mustard powder",
}


def ingredient_display_text(ingredient):
    return ingredient.get("display") or ingredient.get("measure") or ingredient.get("name") or ""


def pantry_entry_text(item):
    quantity = str(item.get("quantity") or "").strip()
    name = str(item.get("name") or "").strip()
    return f"{quantity} {name}".strip() if quantity else name


def ingredient_identity_key(text):
    from ingredient_normalization import canonical_for_product, normalize_text, parse_ingredient

    parsed = parse_ingredient(text)
    canonical = canonical_for_product(parsed.canonical_name) or canonical_for_product(normalize_text(text)) or parsed.canonical_name
    return normalize_text(canonical or text)


def spice_requirements_for_text(text):
    normalized = normalize_cuisine_text(text)
    terms = set()
    for term in SPICE_PANTRY_TERMS:
        if re.search(rf"\b{re.escape(normalize_cuisine_text(term))}s?\b", normalized):
            terms.add(term)
    for alias, canonical in SPICE_PANTRY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}s?\b", normalized):
            terms.add(canonical)
    return terms


def pantry_spice_keys(pantry_items):
    keys = set()
    for item in pantry_items or []:
        keys.update(spice_requirements_for_text(pantry_entry_text(item)))
    return keys


def pantry_ingredient_identity_key(text):
    # Pantry coverage cannot erase a subtype/cut/grade requirement either.
    from product_ontology import describe
    identity = describe(text).to_dict()
    if not identity.get("family"):
        return ingredient_identity_key(text)
    # Whole pantry ingredients can be chopped/sliced/grated during cooking.
    # Keep purchase forms such as ground meat and all subtype/cut constraints.
    if identity.get("form") in {"chopped", "minced", "diced", "sliced", "shredded", "grated"}:
        identity["form"] = None
    for key in ("normalized_text", "evidence", "brand"):
        identity.pop(key, None)
    return json.dumps(identity, sort_keys=True)


def pantry_quantity_buckets(pantry_items):
    from basket_quantity import canonical_quantity, convert_quantity
    from ingredient_normalization import parse_ingredient

    buckets = {}
    for item in pantry_items or []:
        text = pantry_entry_text(item)
        parsed = parse_ingredient(text)
        key = pantry_ingredient_identity_key(text)
        if not key:
            continue
        quantity = canonical_quantity(parsed.quantity, parsed.unit, parsed.canonical_name)
        if quantity.base_quantity is None:
            continue
        bucket = buckets.setdefault(
            key,
            {
                "base_unit": quantity.base_unit,
                "dimension": quantity.dimension,
                "base_quantity": 0.0,
            },
        )
        candidates=[bucket]+bucket.get("alternatives",[])
        for candidate in candidates:
            converted=convert_quantity(quantity,candidate["base_unit"],text)
            if converted.base_quantity is not None:
                candidate["base_quantity"] += converted.base_quantity
                break
        else:
            bucket.setdefault("alternatives",[]).append({
                "base_unit":quantity.base_unit,"dimension":quantity.dimension,
                "base_quantity":quantity.base_quantity})
    return buckets


def pantry_adjusted_ingredient_text(ingredient, pantry_buckets, spice_keys, servings=None):
    key=pantry_ingredient_identity_key(ingredient_display_text(ingredient))
    bucket=pantry_buckets.get(key)
    if not bucket:
        return _pantry_adjusted_single(ingredient,pantry_buckets,spice_keys,servings,key=key)
    remaining=ingredient
    for index,candidate in enumerate([bucket]+bucket.get("alternatives",[])):
        remaining=_pantry_adjusted_single(remaining,{key:candidate},spice_keys,servings if index==0 else None,
                                          key=key if index==0 else None)
        if remaining is None:return None
        remaining={"name":ingredient.get("name"),"display":remaining}
    return ingredient_display_text(remaining)


def _pantry_adjusted_single(ingredient, pantry_buckets, spice_keys, servings=None, *, key=None):
    from basket_quantity import Quantity, canonical_quantity, convert_quantity
    from ingredient_normalization import parse_ingredient

    text = ingredient_display_text(ingredient)
    spice_terms = spice_requirements_for_text(text)
    if spice_terms and spice_terms <= spice_keys:
        return None
    if key is None:
        key = pantry_ingredient_identity_key(text)
    bucket = pantry_buckets.get(key)
    per_person = servings and re.search(r"\bper person\b", normalize_cuisine_text(text))
    if not bucket and not per_person:
        return text
    parsed = parse_ingredient(text)
    if per_person and parsed.quantity is not None:
        parsed.quantity *= max(1, int(servings))
        from recipe_ingredient_adapter import ingredient_with_quantity
        text = ingredient_with_quantity(text, parsed.quantity, parsed.unit)
    required = canonical_quantity(parsed.quantity, parsed.unit, parsed.canonical_name)
    if not bucket or required.base_quantity is None:
        return text
    if bucket["base_unit"] != required.base_unit:
        pantry_quantity = Quantity(
            bucket["base_quantity"],
            bucket["base_unit"],
            bucket["dimension"],
            bucket["base_quantity"],
            bucket["base_unit"],
        )
        pantry_quantity = convert_quantity(pantry_quantity, required.base_unit, text)
        pantry_base = pantry_quantity.base_quantity
    else:
        pantry_base = bucket["base_quantity"]
    if pantry_base is None or pantry_base <= 0:
        return text
    if pantry_base >= required.base_quantity or math.isclose(pantry_base,required.base_quantity,rel_tol=1e-9,abs_tol=1e-9):
        if bucket["base_unit"] == required.base_unit:
            bucket["base_quantity"] = max(0.0, bucket["base_quantity"] - required.base_quantity)
        else:
            required_in_pantry_units = convert_quantity(required, bucket["base_unit"], text)
            if required_in_pantry_units.base_quantity is not None:
                bucket["base_quantity"] = max(0.0, bucket["base_quantity"] - required_in_pantry_units.base_quantity)
            else:
                bucket["base_quantity"] = 0.0
        return None
    remaining_base = required.base_quantity - pantry_base
    bucket["base_quantity"] = 0.0
    remaining = convert_quantity(
        Quantity(remaining_base, required.base_unit, required.dimension, remaining_base, required.base_unit),
        required.unit,
        text,
    )
    if remaining.quantity is None:
        return text
    from recipe_ingredient_adapter import ingredient_with_quantity
    return ingredient_with_quantity(text, remaining.quantity, remaining.unit)
