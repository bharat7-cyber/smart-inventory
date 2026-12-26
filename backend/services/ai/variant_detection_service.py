"""
services/ai/variant_detection_service.py
Catches "variant fraud": the crop passes CLIP similarity against the
invoiced product (so it's clearly the same *brand/line*) but is actually a
different SKU variant than what was billed — classic examples being a
500ml bottle swapped in for a 1L billed unit, or a 6-pack box presented
for what was rung up as a single unit.

This runs only on the path where verify_crop() already decided
score >= MATCH_THRESHOLD, so the bar here is "same product family, wrong
variant" — not "different product entirely" (that's a plain mismatch,
handled earlier).

PRODUCTION SHELL — the heuristics below are deliberately simple
(token-difference rules) so the service is correct-but-conservative out of
the box. Replace `_extract_variant_tokens` / `_compare_tokens` with a
proper attribute-extraction model (size, pack count, flavor) once you have
labeled variant-fraud examples to validate against.
"""
import re
from typing import Tuple

from core.logger import logger

# Token patterns that typically encode a product VARIANT (size/pack/qty),
# as opposed to the base product name.
_SIZE_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s?(ml|l|g|kg|oz|lb)\b", re.IGNORECASE)
_PACK_PATTERN = re.compile(r"(\d+)\s?(pack|pcs|pieces|x)\b", re.IGNORECASE)


class VariantDetectionService:

    def analyze_variant_anomaly(self, expected_product: str, detected_product: str) -> Tuple[bool, str]:
        """
        Returns (is_fraudulent, reason).

        expected_product : the invoice line item name (ground truth for billing)
        detected_product : the closest catalog/snapshot match for the crop,
                            already established to be visually similar enough
                            to pass the base CLIP threshold.
        """
        if not expected_product or not detected_product:
            return False, ""

        if expected_product.strip().lower() == detected_product.strip().lower():
            return False, ""

        expected_size = self._extract_size(expected_product)
        detected_size = self._extract_size(detected_product)
        if expected_size and detected_size and expected_size != detected_size:
            reason = (
                f"Size mismatch: invoice expects '{expected_size}', "
                f"shelf item appears to be '{detected_size}'"
            )
            logger.warning(f"Variant fraud suspected — {reason}")
            return True, reason

        expected_pack = self._extract_pack_count(expected_product)
        detected_pack = self._extract_pack_count(detected_product)
        if expected_pack and detected_pack and expected_pack != detected_pack:
            reason = (
                f"Pack-count mismatch: invoice expects {expected_pack}-pack, "
                f"shelf item appears to be {detected_pack}-pack"
            )
            logger.warning(f"Variant fraud suspected — {reason}")
            return True, reason

        # Same product family, no detectable size/pack signal either way —
        # treat as a benign naming variant (e.g. catalog spelling differs
        # from invoice text) rather than flag fraud on a maybe.
        return False, ""

    @staticmethod
    def _extract_size(text: str) -> str:
        m = _SIZE_PATTERN.search(text or "")
        return f"{m.group(1)}{m.group(2).lower()}" if m else ""

    @staticmethod
    def _extract_pack_count(text: str) -> str:
        m = _PACK_PATTERN.search(text or "")
        return m.group(1) if m else ""


variant_detection_service = VariantDetectionService()
