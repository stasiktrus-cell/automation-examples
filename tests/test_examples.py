import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "01_zakupki"), str(ROOT / "02_sverka")]

from reorder import Item, plan_order  # noqa: E402
from reconcile import Invoice, Payment, reconcile, status  # noqa: E402


def item(stock, in_transit=0, pack=1):
    return Item("X-1", "Товар", "Поставщик", stock, in_transit, pack)


class ReorderTest(unittest.TestCase):
    def test_no_order_when_stock_above_reorder_point(self):
        # 2 шт/день * (3 дня поставки + 5 страховых) = 16; на складе 20
        self.assertIsNone(plan_order(item(20), avg_daily=2, lead_days=3))

    def test_order_rounded_up_to_pack(self):
        # цель 2*(3+5+14)=44, есть 10 -> нужно 34 -> кратно 12 = 36
        line = plan_order(item(10, pack=12), avg_daily=2, lead_days=3)
        self.assertEqual(line.qty, 36)

    def test_goods_in_transit_counted(self):
        self.assertIsNone(plan_order(item(5, in_transit=20), avg_daily=2, lead_days=3))

    def test_no_sales_no_order(self):
        self.assertIsNone(plan_order(item(0), avg_daily=0, lead_days=3))


def inv(number, amount, unp="100", due=date(2026, 10, 10)):
    return Invoice(number, "Клиент", unp, Decimal(amount), due)


def pay(amount, purpose, unp="100"):
    return Payment(date(2026, 10, 5), unp, "Клиент", Decimal(amount), purpose)


class ReconcileTest(unittest.TestCase):
    def paid(self, invoices, payments):
        result, unmatched = reconcile(invoices, payments)
        return {i.number: i.paid for i in result}, unmatched

    def test_match_by_invoice_number(self):
        paid, _ = self.paid([inv("12", "100"), inv("13", "100")],
                            [pay("100", "Оплата по сч.№13")])
        self.assertEqual(paid, {"12": 0, "13": 100})

    def test_match_by_amount_when_no_number(self):
        paid, _ = self.paid([inv("12", "100"), inv("13", "250")],
                            [pay("250", "Оплата согласно счету")])
        self.assertEqual(paid["13"], 250)

    def test_ambiguous_amount_left_unmatched(self):
        _, unmatched = self.paid([inv("12", "100"), inv("13", "100")],
                                 [pay("100", "Оплата за товар")])
        self.assertEqual(len(unmatched), 1)

    def test_word_raschet_is_not_invoice_number(self):
        _, unmatched = self.paid([inv("10", "999")], [pay("50", "Расчет 10 шт")])
        self.assertEqual(len(unmatched), 1)

    def test_other_client_number_not_matched(self):
        _, unmatched = self.paid([inv("12", "100", unp="100")],
                                 [pay("100", "сч 12", unp="200")])
        self.assertEqual(len(unmatched), 1)

    def test_statuses(self):
        today = date(2026, 10, 20)
        self.assertEqual(status(inv("1", "10"), today), "ПРОСРОЧЕН")
        partial = Invoice("1", "К", "1", Decimal(10), date(2026, 10, 30), Decimal(4))
        self.assertEqual(status(partial, today), "частично")


if __name__ == "__main__":
    unittest.main()
