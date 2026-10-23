"""Автозаказ поставщикам по остаткам и продажам.

Берёт остатки склада, историю продаж и справочник поставщиков,
считает, что пора дозаказать, и раскладывает заказы по поставщикам.

Запуск: python reorder.py [папка_с_данными] [папка_для_результата]
"""

import csv
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

HISTORY_DAYS = 30      # за сколько дней считаем средние продажи
SAFETY_DAYS = 5        # страховой запас, в днях продаж
COVER_DAYS = 14        # на сколько дней вперёд заказываем
CSV_DELIMITER = ";"    # русский Excel открывает ; без настроек
CSV_ENCODING = "utf-8-sig"


@dataclass(frozen=True)
class Item:
    sku: str
    name: str
    supplier: str
    stock: int
    in_transit: int
    pack: int


@dataclass(frozen=True)
class OrderLine:
    sku: str
    name: str
    supplier: str
    avg_daily: float
    available: int
    reorder_point: int
    qty: int


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding=CSV_ENCODING, newline="") as f:
        return list(csv.DictReader(f, delimiter=CSV_DELIMITER))


def load_items(path: Path) -> list[Item]:
    items = []
    for i, row in enumerate(read_csv(path), start=2):
        try:
            items.append(Item(
                sku=row["sku"].strip(),
                name=row["name"].strip(),
                supplier=row["supplier"].strip(),
                stock=int(row["stock"]),
                in_transit=int(row.get("in_transit") or 0),
                pack=max(1, int(row.get("pack") or 1)),
            ))
        except (KeyError, ValueError) as e:
            raise ValueError(f"{path.name}, строка {i}: не разобрать ({e})") from e
    return items


def load_lead_times(path: Path) -> dict[str, int]:
    return {r["supplier"].strip(): int(r["lead_days"]) for r in read_csv(path)}


def avg_daily_sales(path: Path, today: date, days: int = HISTORY_DAYS) -> dict[str, float]:
    since = today - timedelta(days=days)
    totals: dict[str, int] = defaultdict(int)
    for row in read_csv(path):
        if since < date.fromisoformat(row["date"]) <= today:
            totals[row["sku"].strip()] += int(row["qty"])
    return {sku: qty / days for sku, qty in totals.items()}


def plan_order(item: Item, avg_daily: float, lead_days: int) -> OrderLine | None:
    """Возвращает строку заказа или None, если запаса хватает."""
    available = item.stock + item.in_transit
    reorder_point = math.ceil(avg_daily * (lead_days + SAFETY_DAYS))
    if avg_daily == 0 or available > reorder_point:
        return None
    target = avg_daily * (lead_days + SAFETY_DAYS + COVER_DAYS)
    need = max(0, math.ceil(target - available))
    qty = math.ceil(need / item.pack) * item.pack
    if qty == 0:
        return None
    return OrderLine(item.sku, item.name, item.supplier,
                     round(avg_daily, 2), available, reorder_point, qty)


def build_orders(items, sales, lead_times) -> list[OrderLine]:
    lines = []
    for item in items:
        if item.supplier not in lead_times:
            raise ValueError(f"Нет срока поставки для поставщика «{item.supplier}»")
        line = plan_order(item, sales.get(item.sku, 0.0), lead_times[item.supplier])
        if line:
            lines.append(line)
    return lines


def write_orders(lines: list[OrderLine], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    by_supplier: dict[str, list[OrderLine]] = defaultdict(list)
    for line in lines:
        by_supplier[line.supplier].append(line)

    files = []
    for supplier, rows in sorted(by_supplier.items()):
        path = out_dir / f"zakaz_{supplier}.csv"
        with path.open("w", encoding=CSV_ENCODING, newline="") as f:
            w = csv.writer(f, delimiter=CSV_DELIMITER)
            w.writerow(["Артикул", "Наименование", "Продаж в день",
                        "Есть (склад+в пути)", "Точка заказа", "Заказать, шт"])
            for r in rows:
                w.writerow([r.sku, r.name, str(r.avg_daily).replace(".", ","),
                            r.available, r.reorder_point, r.qty])
        files.append(path)
    return files


def last_sales_date(path: Path) -> date:
    """Дата последней выгрузки продаж — от неё и считаем."""
    return max(date.fromisoformat(r["date"]) for r in read_csv(path))


def main(data_dir: Path, out_dir: Path) -> None:
    items = load_items(data_dir / "stock.csv")
    today = last_sales_date(data_dir / "sales.csv")
    sales = avg_daily_sales(data_dir / "sales.csv", today)
    lead_times = load_lead_times(data_dir / "suppliers.csv")

    lines = build_orders(items, sales, lead_times)
    files = write_orders(lines, out_dir)

    print(f"Продажи на {today:%d.%m.%Y}. Проверено позиций: {len(items)}, к заказу: {len(lines)}")
    for path in files:
        print(f"  {path.name}")
    for line in lines:
        print(f"  - {line.supplier}: {line.name} — {line.qty} шт")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    here = Path(__file__).parent
    data = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "data"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else here / "out"
    try:
        main(data, out)
    except (OSError, ValueError) as e:
        sys.exit(f"Ошибка: {e}")
