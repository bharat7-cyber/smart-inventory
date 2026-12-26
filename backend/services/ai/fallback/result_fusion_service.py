"""
services/ai/fallback/result_fusion_service.py

Merges and re-ranks candidate results from all pipeline tiers into a single
authoritative identification.

Input tiers (in priority order):
    1. local_catalog  — LocalCatalogSearchService (FAISS, 55K products)
    2. global_search  — GlobalProductSearchService (Open Food Facts + DDG + CLIP zero-shot)
    3. snapshot       — EmbeddingsManager.search_snapshot_memory (self-learned frames)

Fusion strategy: weighted Borda-count rank aggregation with a score-weighted
tiebreaker.  Each source's confidence weight is configurable (see SOURCE_WEIGHTS).

Output: a single FusedIdentification — the best guess for "what product is in
this crop" that the ProductIdentificationService then presents to detection_service.

Design notes:
  • Entirely synchronous — the async global search results are awaited upstream
    and passed in as already-resolved objects.
  • Source weights deliberately keep the local FAISS catalog highest, because its
    55K-product index was curated from confirmed product data; global web results
    carry more noise.
  • The fusion is additive, not eliminative: a product that appears in both
    local_catalog (rank 3) and global_search (rank 1) gets a higher fused score
    than one appearing only in global_search (rank 1).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.logger import logger
from services.ai.catalog.local_catalog_search_service import CatalogSearchResult
from services.ai.fallback.global_product_search_service import GlobalSearchResult

# ── Source weights ─────────────────────────────────────────────────────────────
# Higher weight → results from this source influence the fused ranking more.
SOURCE_WEIGHTS: Dict[str, float] = {
    "local_catalog":          1.0,   # curated, fast, offline
    "snapshot":               0.85,  # self-learned, high precision but narrow
    "open_food_facts":        0.75,  # structured, product-specific
    "open_food_facts_cached": 0.70,
    "ddg_images":             0.55,  # noisier
    "ddg_images_cached":      0.50,
    "clip_zero_shot":         0.40,  # no visual confirmation; text only
    "clip_zero_shot_cached":  0.35,
}

# Minimum fused score to commit to an identification (vs returning "unknown")
FUSION_MIN_SCORE: float = 0.42
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class FusedCandidate:
    """Intermediate candidate before final ranking."""
    product_name: str
    sources: List[str] = field(default_factory=list)
    raw_scores: List[float] = field(default_factory=list)
    borda_score: float = 0.0       # weighted Borda count
    fused_score: float = 0.0       # final rank-weighted cosine aggregate


@dataclass
class FusedIdentification:
    """
    Final authoritative identification emitted by ResultFusionService.
    Consumed by ProductIdentificationService, then detection_service.
    """
    product_name: str
    fused_score: float
    confidence: str                  # "high" | "medium" | "low" | "unknown"
    sources: List[str] = field(default_factory=list)
    all_candidates: List[FusedCandidate] = field(default_factory=list)

    @property
    def identified(self) -> bool:
        return self.fused_score >= FUSION_MIN_SCORE and self.product_name != "unknown"

    @property
    def confidence_level(self) -> str:
        if self.fused_score >= 0.75:
            return "high"
        elif self.fused_score >= 0.55:
            return "medium"
        elif self.fused_score >= FUSION_MIN_SCORE:
            return "low"
        return "unknown"


class ResultFusionService:
    """
    Stateless utility — call fuse() with tier results; get back a FusedIdentification.
    """

    def fuse(
        self,
        local_results: Optional[List[CatalogSearchResult]] = None,
        global_results: Optional[List[GlobalSearchResult]] = None,
        snapshot_results: Optional[List[dict]] = None,    # {"name": str, "score": float}
    ) -> FusedIdentification:
        """
        Merge multi-source results into one ranked identification.

        Parameters
        ----------
        local_results    : ranked hits from LocalCatalogSearchService
        global_results   : ranked hits from GlobalProductSearchService
        snapshot_results : dicts with keys "name" and "score" from snapshot search
        """
        # Normalise to a flat list of (product_name, score, source, rank_in_source)
        flat: List[tuple[str, float, str, int]] = []

        for r in (local_results or []):
            flat.append((r.product_name, r.similarity_score, "local_catalog", r.rank))

        for r in (global_results or []):
            flat.append((r.product_name, r.similarity_score, r.source, r.rank))

        for i, r in enumerate(snapshot_results or []):
            flat.append((r.get("name", ""), r.get("score", 0.0), "snapshot", i + 1))

        if not flat:
            return FusedIdentification(
                product_name="unknown",
                fused_score=0.0,
                confidence="unknown",
            )

        # ── Borda-count aggregation ──────────────────────────────────────────
        # For each source, a candidate at rank r gets (N_source − r) Borda points
        # multiplied by the source weight.  Candidates from multiple sources
        # accumulate points from each appearance.

        # Count entries per source for normalisation
        source_sizes: Dict[str, int] = {}
        for _, _, src, _ in flat:
            source_sizes[src] = source_sizes.get(src, 0) + 1

        # Aggregate by normalised product name (lowercase, strip)
        candidates: Dict[str, FusedCandidate] = {}
        for name, score, src, rank in flat:
            key = name.strip().lower()
            if not key:
                continue
            if key not in candidates:
                candidates[key] = FusedCandidate(product_name=name)
            cand = candidates[key]
            cand.sources.append(src)
            cand.raw_scores.append(score)

            n = source_sizes.get(src, 1)
            weight = SOURCE_WEIGHTS.get(src, 0.5)
            borda_pts = (n - rank) * weight          # higher rank → more pts
            cand.borda_score += borda_pts

        # ── Final fused score ─────────────────────────────────────────────────
        # Combine Borda (rank signal) with max raw score (visual signal).
        # Normalise Borda across candidates so the two signals are on comparable scales.
        if candidates:
            max_borda = max(c.borda_score for c in candidates.values()) or 1.0
            for cand in candidates.values():
                max_raw = max(cand.raw_scores) if cand.raw_scores else 0.0
                normalised_borda = cand.borda_score / max_borda
                # 60% visual score + 40% rank signal
                cand.fused_score = 0.60 * max_raw + 0.40 * normalised_borda

        ranked = sorted(candidates.values(), key=lambda c: c.fused_score, reverse=True)

        best = ranked[0] if ranked else None
        if best and best.fused_score >= FUSION_MIN_SCORE:
            logger.info(
                f"ResultFusion: '{best.product_name}' "
                f"fused={best.fused_score:.4f} sources={best.sources}"
            )
            return FusedIdentification(
                product_name=best.product_name,
                fused_score=best.fused_score,
                confidence=self._confidence_label(best.fused_score),
                sources=list(set(best.sources)),
                all_candidates=ranked[:5],
            )

        logger.debug(
            f"ResultFusion: no candidate above floor={FUSION_MIN_SCORE:.2f}; "
            f"best fused={best.fused_score:.4f if best else 0.0:.4f}"
        )
        return FusedIdentification(
            product_name="unknown",
            fused_score=best.fused_score if best else 0.0,
            confidence="unknown",
            all_candidates=ranked[:5],
        )

    @staticmethod
    def _confidence_label(score: float) -> str:
        if score >= 0.75:
            return "high"
        elif score >= 0.55:
            return "medium"
        return "low"


# ── Singleton ─────────────────────────────────────────────────────────────────
result_fusion_service = ResultFusionService()
