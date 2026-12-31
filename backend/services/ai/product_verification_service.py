"""
services/ai/product_verification_service.py
Performs real-time similarity checks on live camera crops against cached reference images
using normalized CLIP vector dot products (== cosine similarity on unit vectors).

On mismatch, identifies the closest known catalog product via FAISS and returns its name
so the caller can display a meaningful "expected X, got Y" alert.
"""
import numpy as np
from services.ai.embeddings_manager import embeddings_manager
from services.ai.product_embedding_service import product_embedding_service
from core.logger import logger
from services.ai.teach_service import MIN_SCORE, teach_service
from services.ai.barcode_truth_service import barcode_truth_service
from services.ai.variant_detection_service import VariantDetectionService

# Global service instance for variant analysis
variant_detection_service = VariantDetectionService()

# Minimum cosine similarity required to accept a crop as the expected product
MATCH_THRESHOLD = 0.80
IDENTIFICATION_FLOOR = 0.60

# ── Gap 1 fix ──────────────────────────────────────────────────────────────────
# Barcode-sourced references are ground truth. A crop that is visually similar
# to a barcode-confirmed reference at this (intentionally lower) floor is
# accepted unconditionally — the barcode scan already validated the identity.
# Using MATCH_THRESHOLD as the floor would be circular: a scraped image at 0.78
# would fail even though a confirmed barcode reference at 0.78 means it IS the
# correct product. Hence a separate, lower constant.
BARCODE_TRUTH_FLOOR = 0.70
# ──────────────────────────────────────────────────────────────────────────────


class ProductVerificationService:

    def verify_crop(self, crop: np.ndarray, active_invoice_product: str, barcode_verified: bool = False) -> dict:
        # Products taught by the owner are decided by photo similarity.
        if crop is not None and crop.size and teach_service.knows(active_invoice_product):
            name, score = teach_service.best_match(crop)
            ok = score >= MIN_SCORE and name == active_invoice_product.strip().lower()
            return {
                "status": "match" if ok else "mismatch",
                "invoice_product": active_invoice_product,
                "similarity_score": score,
                "detected_product": name if score >= MIN_SCORE else "unknown",
                "variant_fraud": False,
                "variant_reason": "",
            }

        """
        1. Encodes the bounding-box crop to a 512-dim CLIP embedding.
        2. Computes max cosine similarity against all cached reference embeddings
           for the active invoice product (falls back to zero-shot text if none cached).
        3. If similarity >= MATCH_THRESHOLD  → returns status='match' or 'variant_fraud'.
        4. If similarity <  MATCH_THRESHOLD  → queries the FAISS catalog index to find
           the closest known product and returns status='mismatch' with detected_product.
        """
        # --- Guard clauses ---
        if crop is None or crop.size == 0 or not active_invoice_product:
            return {
                "status": "mismatch",
                "invoice_product": active_invoice_product or "",
                "similarity_score": 0.0,
                "detected_product": "unknown",
                "variant_fraud": False,
                "variant_reason": ""
            }

        # 1. If barcode is verified upstream, bypass downstream visual checks with trusted flag
        if barcode_verified:
            return {
                "status": "match",
                "invoice_product": active_invoice_product,
                "similarity_score": 1.0,
                "variant_fraud": False,
                "variant_reason": ""
            }

        # 2. Encode the bounding-box crop to a CLIP embedding
        crop_embedding = embeddings_manager.encode_image(crop)
        if crop_embedding is None:
            detected_product = self._identify_closest_product(crop)
            return {
                "status": "mismatch",
                "invoice_product": active_invoice_product,
                "similarity_score": 0.0,
                "detected_product": detected_product,
                "variant_fraud": False,
                "variant_reason": "Failed to generate image embedding"
            }

        crop_embedding = crop_embedding.flatten()

        # 3. Fetch cached reference embeddings for the active invoice product
        refs = product_embedding_service.get_embeddings_for_product(active_invoice_product)

        score = 0.0
        if refs:
            # ── Gap 1 fix ────────────────────────────────────────────────────
            # Separate barcode-sourced references from everything else.
            # Barcode references are scan-confirmed ground truth; if the crop
            # is reasonably similar to ANY of them (>= BARCODE_TRUTH_FLOOR),
            # force the score to MATCH_THRESHOLD so it always passes.
            # Non-barcode references are weighted as before.
            barcode_ref_scores = []
            weighted_scores = []

            for ref in refs:
                if "embedding" not in ref or ref["embedding"] is None:
                    continue
                ref_emb = ref["embedding"].flatten()
                sim = float(np.dot(crop_embedding, ref_emb))
                source = ref.get("source", "")
                weight = barcode_truth_service.get_source_weight(source)

                if "barcode" in source.lower():
                    barcode_ref_scores.append(sim)
                else:
                    weighted_scores.append(sim * weight)

            if barcode_ref_scores and max(barcode_ref_scores) >= BARCODE_TRUTH_FLOOR:
                # Barcode reference is authoritative — treat as definitive match
                score = MATCH_THRESHOLD
                logger.info(
                    f"Barcode reference accepted crop for '{active_invoice_product}' "
                    f"(barcode_sim={max(barcode_ref_scores):.4f})"
                )
            elif weighted_scores:
                score = max(weighted_scores)
            # ─────────────────────────────────────────────────────────────────

        else:
            # Fallback to zero-shot text similarity if supported by embeddings_manager
            if hasattr(embeddings_manager, "encode_text"):
                text_emb = embeddings_manager.encode_text(active_invoice_product)
                if text_emb is not None:
                    score = float(np.dot(crop_embedding, text_emb.flatten()))

        # 4. Check threshold and evaluate results
        if score >= MATCH_THRESHOLD:
            detected_product = self._identify_closest_product(crop)
            is_fraudulent, reason = variant_detection_service.analyze_variant_anomaly(
                active_invoice_product, detected_product
            )
            if is_fraudulent:
                return {
                    "status": "variant_fraud",
                    "expected": active_invoice_product,
                    "detected": detected_product,
                    "similarity_score": score,
                    "reason": reason
                }
            return {
                "status": "match",
                "invoice_product": active_invoice_product,
                "similarity_score": score,
                "variant_fraud": False,
                "variant_reason": ""
            }
        else:
            detected_product = self._identify_closest_product(crop)
            return {
                "status": "mismatch",
                "invoice_product": active_invoice_product,
                "similarity_score": score,
                "detected_product": detected_product,
                "variant_fraud": False,
                "variant_reason": ""
            }

    def _identify_closest_product(self, crop: np.ndarray) -> str:
        """Identifies the closest known catalog product via FAISS."""
        if crop is None or crop.size == 0:
            return "unknown"

        # 1. Try FAISS catalog index primary search
        try:
            catalog_results = embeddings_manager.search_similar_products(crop, k=1)
            if catalog_results:
                best = catalog_results[0]
                if best.similarity_score >= IDENTIFICATION_FLOOR and best.product_name:
                    logger.info(
                        f"Closest catalog match: '{best.product_name}' "
                        f"(score={best.similarity_score:.4f})"
                    )
                    return best.product_name
        except Exception as e:
            logger.error(f"FAISS catalog search failed during mismatch identification: {e}")

        # 2. Try snapshot FAISS index as secondary fallback
        try:
            snap_results = embeddings_manager.search_snapshot_memory(crop, k=1)
            if snap_results:
                snap_id, score, product_id = snap_results[0]
                if score >= IDENTIFICATION_FLOOR and product_id:
                    # Resolve product_id → name via the catalog id_name_map
                    name = embeddings_manager._catalog_id_name_map.get(product_id, "")
                    if name:
                        logger.info(
                            f"Closest snapshot match: '{name}' (score={score:.4f})"
                        )
                        return name
        except Exception as e:
            logger.error(f"FAISS snapshot search failed during mismatch identification: {e}")

        return "unknown"


product_verification_service = ProductVerificationService()
