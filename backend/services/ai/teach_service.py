"""Remembers products the owner has taught: CLIP embeddings saved on disk."""
from pathlib import Path

import numpy as np

from services.ai.embeddings_manager import embeddings_manager

STORE = Path(__file__).resolve().parents[2] / "data" / "taught_products.npz"
MIN_SCORE = 0.75


class TeachService:
    def __init__(self):
        self.items = {}  # name -> array of embeddings
        if STORE.exists():
            with np.load(STORE) as saved:
                self.items = {k: saved[k] for k in saved.files}

    def add(self, name, crop) -> int:
        emb = embeddings_manager.encode_image(crop)
        if not np.any(emb):
            raise ValueError("Could not read the photo")
        key = name.strip().lower()
        old = self.items.get(key, np.empty((0, emb.size), dtype=np.float32))
        self.items[key] = np.vstack([old, emb])[-30:]
        STORE.parent.mkdir(parents=True, exist_ok=True)
        np.savez(STORE, **self.items)
        return len(self.items[key])

    def knows(self, name) -> bool:
        return name.strip().lower() in self.items

    def best_match(self, crop):
        """(name, score) of the closest taught product."""
        emb = embeddings_manager.encode_image(crop)
        return max(((n, float(np.max(v @ emb))) for n, v in self.items.items()),
                   key=lambda x: x[1], default=("", 0.0))


teach_service = TeachService()
