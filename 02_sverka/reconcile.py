"""Сверка оплат: выставленные счета против банковской выписки.

1. Ищет номер счёта в назначении платежа.
2. Если номера нет — подбирает открытый счёт того же клиента (по УНП) с той же суммой.
3. Выдаёт статус по каждому счёту и список платежей, которые не удалось привязать.

Запуск: python reconcile.py [папка_с_данными] [папка_для_результата]
"""

import csv
import re
import sys
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

CSV_DELIMITER = ";"
CSV_ENCODING = "utf-8-sig"
# «сч. 245», «счет №245», «счёт-фактура 245», «по сч.№ 245»
INVOICE_RE = re.compile(r"(?<![а-яё])сч[её]?т?[а-я\-]*\.?\s*(?:№\s*)?(\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class Invoice:
    number: str
    client: str
    unp: str
    amount: Decimal
    due: date
    paid: Decimal = Decimal("0")


@dataclass(frozen=True)
class Payment:
    date: date
    unp: str
    payer: str
    amount: Decimal
    purpose: str


def money(text: str) -> Decimal:
    try:
        return Decimal(text.replace(" ", "").replace(",", "."))
    except InvalidOperation as e:
        raise ValueError(f"не сумма: «{text}»") from e


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding=CSV_ENCODING, newline="") as f:
        return list(csv.DictReader(f, delimiter=CSV_DELIMITER))


def load_invoices(path: Path) -> list[Invoice]:
    return [Invoice(r["number"].strip(), r["client"].strip(), r["unp"].strip(),
                    money(r["amount"]), date.fromisoformat(r["due"]))
            for r in read_csv(path)]


def load_payments(path: Path) -> list[Payment]:
    return [Payment(date.fromisoformat(r["date"]), r["unp"].strip(), r["payer"].strip(),
                    money(r["amount"]), r["purpose"].strip())
            for r in read_csv(path)]


def find_invoice(payment: Payment, invoices: dict[str, Invoice]) -> str | None:
    """Номер счёта, к которому относится платёж, или None."""
    for num in INVOICE_RE.findall(payment.purpose):
        inv = invoices.get(num)
        if inv and inv.unp == payment.unp:
            return num
    # Номера нет — ищем единственный открытый счёт клиента на ту же сумму
    candidates = [n for n, inv in invoices.items()
                  if inv.unp == payment.unp and inv.paid == 0 and inv.amount == payment.amount]
    return candidates[0] if len(candidates) == 1 else None


def reconcile(invoices: list[Invoice], payments: list[Payment]):
    by_number = {inv.number: inv for inv in invoices}
    unmatched = []
    for p in sorted(payments, key=lambda p: p.date):
        num = find_invoice(p, by_number)
        if num is None:
            unmatched.append(p)
            continue
        inv = by_number[num]
        by_number = {**by_number, num: replace(inv, paid=inv.paid + p.amount)}
    return list(by_number.values()), unmatched


def status(inv: Invoice, today: date) -> str:
    if inv.paid == inv.amount:
        return "оплачен"
    if inv.paid > inv.amount:
        return "переплата"
    overdue = today > inv.due
    if inv.paid == 0:
        return "ПРОСРОЧЕН" if overdue else "ждём оплату"
    return "частично, ПРОСРОЧЕН" if overdue else "частично"


def fmt(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",")


def write_report(invoices, unmatched, today: date, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "sverka.csv"
    with path.open("w", encoding=CSV_ENCODING, newline="") as f:
        w = csv.writer(f, delimiter=CSV_DELIMITER)
        w.writerow(["Счёт", "Клиент", "Сумма", "Оплачено", "Долг", "Срок", "Статус"])
        for inv in invoices:
            w.writerow([inv.number, inv.client, fmt(inv.amount), fmt(inv.paid),
                        fmt(max(Decimal(0), inv.amount - inv.paid)),
                        f"{inv.due:%d.%m.%Y}", status(inv, today)])
        w.writerow([])
        w.writerow(["Не привязанные платежи"])
        w.writerow(["Дата", "Плательщик", "УНП", "Сумма", "Назначение"])
        for p in unmatched:
            w.writerow([f"{p.date:%d.%m.%Y}", p.payer, p.unp, fmt(p.amount), p.purpose])
    return path


def main(data_dir: Path, out_dir: Path, today: date) -> None:
    invoices = load_invoices(data_dir / "invoices.csv")
    payments = load_payments(data_dir / "bank.csv")
    result, unmatched = reconcile(invoices, payments)
    path = write_report(result, unmatched, today, out_dir)

    debt = sum((max(Decimal(0), i.amount - i.paid) for i in result), Decimal(0))
    overdue = [i for i in result if "ПРОСРОЧЕН" in status(i, today)]
    print(f"Счетов: {len(result)}, платежей: {len(payments)}, не привязано: {len(unmatched)}")
    print(f"Дебиторка: {fmt(debt)} BYN, просрочено счетов: {len(overdue)}")
    for inv in overdue:
        print(f"  - {inv.client}, счёт {inv.number}: долг {fmt(inv.amount - inv.paid)} BYN")
    print(f"Отчёт: {path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    here = Path(__file__).parent
    data = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "data"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else here / "out"
    try:
        main(data, out, date.today())
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"Ошибка: {e}")
