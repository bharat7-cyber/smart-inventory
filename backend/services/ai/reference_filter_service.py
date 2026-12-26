"""
services/ai/reference_filter_service.py
DBSCAN-based cluster cleaning layout using CLIP embeddings to reject visual noise.

Gap 4 fixes applied:
  - Two-pass DBSCAN:
      Pass 1 (unchanged): seed clusters from core points (as before).
      Pass 2 (new)      : absorb border points — unclaimed unique indices that
                          fall within eps of an already-assigned core point are
                          now pulled into that cluster.  The original single-pass
                          code left these as noise (label = -1), silently
                          shrinking the dominant cluster and causing valid
                          reference images to be discarded.

  - Adaptive min_samples: scales with reference count instead of being fixed at 2.
      For ≤ 8 images min_samples stays at 2 (identical to original behaviour).
      For larger sets it grows to len(unique_indices) // 4, making the density
      criterion slightly stricter and preventing one-off outlier images from
      forming their own spurious clusters that could flip the dominant-cluster
      selection.
"""
import numpy as np
import cv2
from typing import List
from services.ai.embeddings_manager import embeddings_manager


class ReferenceFilterService:
    def cluster_and_clean_references(self, image_paths: List[str]) -> List[str]:
        """Calculates densities, eliminates duplicates, and keeps the dominant cluster."""
        if len(image_paths) < 3:
            return image_paths  # Return unmodified if sample count is insufficient to find outliers

        embeddings = []
        valid_paths = []

        for p in image_paths:
            try:
                img = cv2.imread(p)
                if img is not None:
                    emb = embeddings_manager.encode_image(img)
                    if emb is not None and not np.all(emb == 0):
                        embeddings.append(emb.flatten())
                        valid_paths.append(p)
            except Exception:
                continue

        if not embeddings:
            return image_paths

        X = np.array(embeddings)
        n_samples = len(X)

        # Compute pairwise distance matrix (Cosine Distance = 1 - Cosine Similarity)
        # Since vectors are L2-normalized, the dot product is the cosine similarity.
        dot_product = np.dot(X, X.T)
        dist_matrix = 1.0 - np.clip(dot_product, -1.0, 1.0)

        # Surgical dynamic duplicate identification filter
        unique_indices = []
        for idx in range(n_samples):
            is_dup = False
            for prev in unique_indices:
                if dist_matrix[idx, prev] < 0.02:  # Extremely close vectors indicate near duplicates
                    is_dup = True
                    break
            if not is_dup:
                unique_indices.append(idx)

        if not unique_indices:
            return []

        # ── Gap 4 fix: adaptive min_samples ────────────────────────────────────
        # For small reference sets (≤ 8 items after de-dup) keep min_samples = 2
        # so the original behaviour is preserved.  For larger sets raise the bar
        # to ~25 % of unique references, preventing outlier singletons from
        # forming clusters that could become the "dominant" one.
        eps = 0.35
        min_samples = max(2, len(unique_indices) // 4)
        # ────────────────────────────────────────────────────────────────────────

        labels = -1 * np.ones(n_samples)
        cluster_id = 0

        # ── Gap 4 fix: two-pass DBSCAN ─────────────────────────────────────────
        #
        # Pass 1 — seed clusters from core points (same logic as before).
        # A point is a "core point" if at least min_samples unique neighbours
        # (including itself) lie within eps.  All those neighbours are immediately
        # labelled with the new cluster_id.
        for i in unique_indices:
            if labels[i] != -1:
                continue
            neighbors = [j for j in unique_indices if dist_matrix[i, j] <= eps]
            if len(neighbors) >= min_samples:
                labels[i] = cluster_id
                for n in neighbors:
                    if labels[n] == -1:
                        labels[n] = cluster_id
                cluster_id += 1

        # Pass 2 — absorb border points.
        # A border point is a unique index still labelled -1 (noise) that sits
        # within eps of at least one already-assigned point.  Assign it to the
        # nearest such cluster.  This is the step the original code omitted,
        # causing valid reference images near the edge of a cluster to be
        # discarded as noise even though they genuinely belonged to the dominant
        # product family.
        for i in unique_indices:
            if labels[i] != -1:
                continue  # already clustered
            best_label = -1
            best_dist = float('inf')
            for j in unique_indices:
                if labels[j] != -1 and dist_matrix[i, j] <= eps:
                    if dist_matrix[i, j] < best_dist:
                        best_dist = dist_matrix[i, j]
                        best_label = int(labels[j])
            if best_label != -1:
                labels[i] = best_label
        # ────────────────────────────────────────────────────────────────────────

        # Locate dominant cluster index
        counts = {}
        for lbl in labels:
            if lbl != -1:
                counts[lbl] = counts.get(lbl, 0) + 1

        if not counts:
            # If no dense cluster is identified, fall back to preserving unique
            # items to avoid data starvation
            return [valid_paths[i] for i in unique_indices]

        dominant_cluster = max(counts, key=counts.get)

        clean_paths = []
        for idx in unique_indices:
            if labels[idx] == dominant_cluster:
                clean_paths.append(valid_paths[idx])

        return clean_paths


reference_filter_service = ReferenceFilterService()
