"""Apply explicit Mercato weight-order terms from a verified C-Town row."""
import math
import re


def with_store_weight_terms(feature, row):
    if row.get("retailer") != "ctown" or row.get("price_basis") != "weight":
        return feature
    metadata = row.get("source_metadata") or {}
    if metadata.get("product_pricing_type") != "pound" or metadata.get("unit_of_measurement") != "per lb":
        return feature
    if not re.fullmatch(r"\$[0-9]+\.[0-9]{2}/(?:lb|pound)", feature.get("raw_price") or ""):
        return feature
    warnings = feature.get("package_parse_warnings") or []
    if set(warnings) - {
        "package size unavailable", "source explicitly marks checkout price as estimated",
        "source purchase minimum/increment not supported by staging cost adapter",
    }:
        return feature
    minimum = metadata.get("minimum_quantity")
    increment = metadata.get("quantity_increment")
    maximum = metadata.get("maximum_quantity")
    values = (minimum, increment) if maximum is None else (minimum, increment, maximum)
    if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0 for value in values):
        return feature
    if maximum is not None and maximum < minimum:
        return feature
    return {
        **feature,
        "store_weight_terms": (minimum, increment, maximum),
    }
