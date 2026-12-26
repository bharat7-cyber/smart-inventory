"""
services/ai/barcode_truth_service.py
Assigns a trust weight to a reference embedding based on where the
reference image came from. Barcode-confirmed references are ground truth
(handled specially upstream in product_verification_service.verify_crop);
this service weights everything else on a sliding scale so that, e.g., a
manually-uploaded "hero shot" product photo isn't trusted as much as a
photo captured directly off the shelf during a verified sale.

PRODUCTION SHELL — tune weights against real precision/recall data once
enough verified-vs-mismatch history exists in the snapshot DB.
"""
from typing import Dict

from core.logger import logger

# Source tag -> trust weight. Higher = more trustworthy reference image.
# "barcode*" sources never reach this table — verify_crop() intercepts them
# at BARCODE_TRUTH_FLOOR before weighting is even considered.
_SOURCE_WEIGHTS: Dict[str, float] = {
    "verified_sale_snapshot": 1.00,   # crop from a line-crossing that was itself verified
    "manual_admin_upload": 0.90,      # staff-uploaded reference photo
    "catalog_scrape": 0.70,           # auto-scraped product image (global search results)
    "user_submission": 0.55,          # unverified end-user submitted photo
    "unknown": 0.50,
}

_DEFAULT_WEIGHT = 0.50


class BarcodeTruthService:
    """
    Despite the name (kept for backward import-compatibility with
    product_verification_service.py), this service weights ALL non-barcode
    reference sources — barcode sources are handled as an unconditional
    truth floor by the caller, not via a weight here.
    """

    def get_source_weight(self, source: str) -> float:
        if not source:
            return _DEFAULT_WEIGHT
        key = source.strip().lower()
        weight = _SOURCE_WEIGHTS.get(key, _DEFAULT_WEIGHT)
        if key not in _SOURCE_WEIGHTS:
            logger.debug(f"Unknown reference source '{source}' — using default weight {_DEFAULT_WEIGHT}")
        return weight

    def register_source_weight(self, source: str, weight: float) -> None:
        """Allow runtime tuning (e.g. from an admin endpoint) without redeploying."""
        clamped = max(0.0, min(1.0, weight))
        _SOURCE_WEIGHTS[source.strip().lower()] = clamped
        logger.info(f"Updated source weight: '{source}' -> {clamped}")


barcode_truth_service = BarcodeTruthService()
