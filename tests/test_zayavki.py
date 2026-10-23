import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "03_zayavki"))

from parse_requests import check  # noqa: E402

CATALOG = {"A-1": {"sku": "A-1", "name": "Кофе 1 кг", "unit": "упак"}}


def answer(items, type_="заказ", client="Кофейня", unclear=()):
    return {"type": type_, "client": client, "contact": "+375 29 000", "delivery_date": None,
            "address": None, "items": items, "summary": "заказ", "unclear": list(unclear)}


class CheckTest(unittest.TestCase):
    def test_clean_order_has_no_problems(self):
        rows = check(answer([{"sku": "A-1", "client_text": "кофе", "qty": 3}]), CATALOG, "m")
        self.assertEqual((rows[0].name, rows[0].qty, rows[0].problems), ("Кофе 1 кг", "3", ""))

    def test_made_up_sku_is_flagged(self):
        rows = check(answer([{"sku": "Z-999", "client_text": "сироп", "qty": 2}]), CATALOG, "m")
        self.assertEqual(rows[0].sku, "")
        self.assertIn("нет в каталоге", rows[0].problems)

    def test_missing_qty_is_flagged(self):
        rows = check(answer([{"sku": "A-1", "client_text": "кофе", "qty": None}]), CATALOG, "m")
        self.assertIn("количество", rows[0].problems)

    def test_order_without_client_is_flagged(self):
        data = answer([{"sku": "A-1", "client_text": "кофе", "qty": 1}], client=None)
        data["contact"] = None
        self.assertIn("кто клиент", check(data, CATALOG, "m")[0].problems)

    def test_question_without_items_gives_one_row(self):
        rows = check(answer([], type_="вопрос"), CATALOG, "m")
        self.assertEqual((len(rows), rows[0].type), (1, "вопрос"))


if __name__ == "__main__":
    unittest.main()
