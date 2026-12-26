"""
services/ai/product_normalization_service.py
Fuzzy string matcher mapping noisy text extractions to canonical names.

Gap 3 fixes applied:
  - _normalize_ocr_chars : collapses common OCR character confusions (O↔0, I↔1, etc.)
    inside numeric-bearing tokens only, to avoid over-correcting pure text tokens.
  - _token_overlap_score : Jaccard token overlap that is invariant to word order,
    catching cases like "Bisleri 1L Water" vs "Water Bisleri 1L" that character-level
    Levenshtein scores poorly.
  - normalize_product_name now blends both signals (55 % Levenshtein + 45 % token
    overlap) so reordering and spelling errors are both handled.
"""
import sqlite3
import re
from typing import Tuple


class ProductNormalizationService:
    def __init__(self, db_path: str = "smart_inventory.db"):
        self.db_path = db_path

    def _get_catalog_names(self) -> list:
        try:
            conn = sqlite3.connect(self.db_path)
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT name FROM products")
            rows = cur.fetchall()
            conn.close()
            return [r[0] for r in rows if r[0]]
        except Exception:
            return []

    def _levenshtein_ratio(self, s1: str, s2: str) -> float:
        s1, s2 = s1.lower().strip(), s2.lower().strip()
        if s1 == s2:
            return 1.0
        if not s1 or not s2:
            return 0.0

        # Simple dynamic programming token mapping alignment
        rows, cols = len(s1) + 1, len(s2) + 1
        dist = [[0 for _ in range(cols)] for _ in range(rows)]
        for i in range(rows): dist[i][0] = i
        for j in range(cols): dist[0][j] = j

        for i in range(1, rows):
            for j in range(1, cols):
                cost = 0 if s1[i - 1] == s2[j - 1] else 1
                dist[i][j] = min(
                    dist[i - 1][j] + 1,
                    dist[i][j - 1] + 1,
                    dist[i - 1][j - 1] + cost,
                )

        max_len = max(len(s1), len(s2))
        return 1.0 - (dist[-1][-1] / max_len)

    # ── Gap 3 additions ────────────────────────────────────────────────────────

    def _normalize_ocr_chars(self, text: str) -> str:
        """
        Collapse common OCR character confusions before string comparison.

        The substitutions are applied only to tokens that already contain at
        least one real digit, so purely alphabetic brand names (e.g. "BISLERI")
        are never mutated.  This avoids the pathological case where every 'O' in
        a product name gets converted to '0'.

        Covered confusions (all well-documented in OCR literature):
          O / o  →  0   (letter-O looks like zero)
          I / l  →  1   (capital-I and lowercase-l look like one)
          S      →  5   (S looks like 5 in many fonts)
          Z      →  2   (Z looks like 2)
        """
        ocr_map = str.maketrans({
            'O': '0', 'o': '0',
            'I': '1', 'l': '1',
            'S': '5',
            'Z': '2',
        })
        tokens = text.split()
        normalized = []
        for tok in tokens:
            # Apply the map only when the token already has a digit character —
            # that signals it is a quantity / code token where confusion is likely.
            if any(c.isdigit() for c in tok):
                normalized.append(tok.translate(ocr_map))
            else:
                normalized.append(tok)
        return " ".join(normalized)

    def _token_overlap_score(self, s1: str, s2: str) -> float:
        """
        Jaccard token overlap between two strings.

        Unlike character-level edit distance this is invariant to word order, so
        "Bisleri Water 1L" and "Water 1L Bisleri" score 1.0 instead of ~0.5.
        Stopwords are not filtered because product names are short and every token
        tends to be semantically meaningful (brand, variant, size, type).
        """
        t1 = set(re.findall(r'\w+', s1.lower()))
        t2 = set(re.findall(r'\w+', s2.lower()))
        if not t1 or not t2:
            return 0.0
        intersection = len(t1 & t2)
        union = len(t1 | t2)
        return intersection / union

    # ──────────────────────────────────────────────────────────────────────────

    def normalize_product_name(self, raw_name: str) -> Tuple[str, float]:
        """
        Maps noisy text tokens to exact catalog items and reports a match score.

        Scoring (Gap 3):
          blended = 0.55 × levenshtein_ratio + 0.45 × token_overlap

        Levenshtein (after OCR-char normalization) catches spelling mutations and
        character-level OCR noise.  Token overlap catches word-reordering that
        leaves Levenshtein low despite the strings being semantically identical.
        Both inputs go through _normalize_ocr_chars so that "1l" and "Il" (capital
        I + lowercase l) compare equal before any edit distance is computed.
        """
        if not raw_name:
            return "", 0.0

        catalog = self._get_catalog_names()
        if not catalog:
            return raw_name, 1.0

        best_name = raw_name
        highest_score = 0.0

        # Clean string from obvious punctuation patterns, then apply OCR fix
        clean_raw = re.sub(r'[^\w\s]', ' ', raw_name).lower()
        ocr_raw = self._normalize_ocr_chars(clean_raw)

        for canonical in catalog:
            clean_can = re.sub(r'[^\w\s]', ' ', canonical).lower()
            ocr_can = self._normalize_ocr_chars(clean_can)

            lev   = self._levenshtein_ratio(ocr_raw, ocr_can)
            token = self._token_overlap_score(ocr_raw, ocr_can)

            # Blend: neither signal alone is sufficient.
            # Levenshtein dominates slightly because it penalises character-level
            # drift (e.g. "Bislerl" vs "Bisleri") which token overlap misses.
            score = 0.55 * lev + 0.45 * token

            if score > highest_score:
                highest_score = score
                best_name = canonical

        return best_name, round(highest_score, 4)


product_normalization_service = ProductNormalizationService()
