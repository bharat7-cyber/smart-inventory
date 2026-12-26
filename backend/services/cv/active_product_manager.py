"""
services/cv/active_product_manager.py

Tracks active invoice items and paused counts.
Used for barcode-based product switching and resume counting.
"""

from typing import Dict, Optional


class ActiveProductManager:

    def __init__(self):
        self.active_items: Dict[int, int] = {}
        self.product_names: Dict[int, str] = {}
        self.saved_counts: Dict[int, Dict[int, int]] = {}

    def set_active_product(
        self,
        invoice_id: int,
        item_id: int,
        product_name: str,
        resume_count: int = 0,
    ):
        self.active_items[invoice_id] = item_id
        self.product_names[invoice_id] = product_name

        if invoice_id not in self.saved_counts:
            self.saved_counts[invoice_id] = {}

        self.saved_counts[invoice_id][item_id] = resume_count

    def get_active_item(self, invoice_id: int) -> Optional[int]:
        return self.active_items.get(invoice_id)

    def get_active_product_name(self, invoice_id: int) -> Optional[str]:
        return self.product_names.get(invoice_id)

    def pause_current_product(
        self,
        invoice_id: int,
        current_count: int,
    ):
        item_id = self.active_items.get(invoice_id)

        if item_id is None:
            return

        if invoice_id not in self.saved_counts:
            self.saved_counts[invoice_id] = {}

        self.saved_counts[invoice_id][item_id] = current_count

    def get_saved_count(
        self,
        invoice_id: int,
        item_id: int,
    ) -> Optional[int]:

        if invoice_id not in self.saved_counts:
            return None

        return self.saved_counts[invoice_id].get(item_id)

    def clear_invoice(self, invoice_id: int):
        self.active_items.pop(invoice_id, None)
        self.product_names.pop(invoice_id, None)
        self.saved_counts.pop(invoice_id, None)


active_product_manager = ActiveProductManager()