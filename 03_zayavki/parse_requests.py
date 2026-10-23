"""Разбор входящих заявок (почта, Telegram) с помощью Claude.

Клиенты пишут свободным текстом: «закиньте 2 коробки сливок и палочки пару пачек».
Claude превращает текст в структуру: тип обращения, клиент, контакт, товары из каталога,
количество, дата и адрес доставки. Затем код сам проверяет ответ по каталогу:
неизвестный артикул, непонятное количество или «как в прошлый раз» уходят человеку на проверку.

Запуск:
    python parse_requests.py          # нужен ключ: переменная ANTHROPIC_API_KEY
    python parse_requests.py --demo   # без ключа, на сохранённых примерах ответов
"""

import csv
import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

CSV_DELIMITER = ";"
CSV_ENCODING = "utf-8-sig"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
MAX_TOKENS = 4000
AUTH_ERRORS = (401, 403)  # при них нет смысла продолжать по остальным заявкам
REQUEST_TYPES = ["заказ", "вопрос", "претензия", "другое"]

SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": REQUEST_TYPES},
        "client": {"type": ["string", "null"]},
        "contact": {"type": ["string", "null"], "description": "телефон или email"},
        "delivery_date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
        "address": {"type": ["string", "null"]},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sku": {"type": ["string", "null"], "description": "артикул из каталога или null"},
                    "client_text": {"type": "string", "description": "как товар назвал клиент"},
                    "qty": {"type": ["integer", "null"]},
                },
                "required": ["sku", "client_text", "qty"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string", "description": "суть обращения одной фразой"},
        "unclear": {"type": "array", "items": {"type": "string"},
                    "description": "что непонятно и требует уточнения у клиента"},
    },
    "required": ["type", "client", "contact", "delivery_date", "address",
                 "items", "summary", "unclear"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """Ты разбираешь входящие обращения клиентов оптовой компании.
Извлеки данные строго из текста сообщения. Ничего не додумывай.

Правила:
- sku бери только из каталога ниже. Если товара нет в каталоге или неясно, какой именно, ставь sku = null.
- qty — целое число в единицах каталога. «Пару» = 2. Если количество не указано, ставь null.
- Относительные даты («во вторник», «к пятнице») переводи в YYYY-MM-DD от сегодняшней даты.
- Всё, что нужно уточнить у клиента, перечисли в unclear.

Каталог (артикул; наименование; единица):
{catalog}"""


@dataclass(frozen=True)
class Row:
    source: str
    type: str
    client: str
    contact: str
    delivery: str
    sku: str
    name: str
    qty: str
    problems: str


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding=CSV_ENCODING, newline="") as f:
        return list(csv.DictReader(f, delimiter=CSV_DELIMITER))


def ask_claude(client, system: str, text: str, today: date) -> dict:
    """Один запрос к Claude, ответ — JSON по схеме SCHEMA."""
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        output_config={"effort": "low",
                       "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user",
                   "content": f"Сегодня {today:%Y-%m-%d} ({today:%A}).\n\nСообщение:\n{text}"}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("модель отказалась обрабатывать сообщение")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("ответ обрезан по лимиту токенов")
    body = next(b.text for b in response.content if b.type == "text")
    return json.loads(body)


def check(data: dict, catalog: dict[str, dict], source: str) -> list[Row]:
    """Проверяет ответ модели по каталогу. Ничего не принимает на веру."""
    base = dict(source=source, type=data["type"], client=data["client"] or "",
                contact=data["contact"] or "", delivery=data["delivery_date"] or "")
    common = list(data["unclear"])
    if data["type"] == "заказ" and not data["contact"] and not data["client"]:
        common.append("не понятно, кто клиент")

    if not data["items"]:
        return [Row(**base, sku="", name=data["summary"], qty="",
                    problems="; ".join(common))]

    rows = []
    for item in data["items"]:
        problems = list(common)
        sku = item["sku"]
        if sku not in catalog:
            problems.append(f"нет в каталоге: «{item['client_text']}»")
            sku = None
        if item["qty"] is None or item["qty"] <= 0:
            problems.append("не указано количество")
        name = catalog[sku]["name"] if sku else item["client_text"]
        rows.append(Row(**base, sku=sku or "", name=name,
                        qty="" if item["qty"] is None else str(item["qty"]),
                        problems="; ".join(problems)))
    return rows


def write_rows(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding=CSV_ENCODING, newline="") as f:
        w = csv.writer(f, delimiter=CSV_DELIMITER)
        w.writerow(["Источник", "Тип", "Клиент", "Контакт", "Доставка",
                    "Артикул", "Товар", "Кол-во", "Что проверить"])
        for r in rows:
            w.writerow([r.source, r.type, r.client, r.contact, r.delivery,
                        r.sku, r.name, r.qty, r.problems])


def make_extractor(demo: bool, data_dir: Path, catalog_text: str):
    """Возвращает функцию «имя файла, текст -> JSON»: живой Claude или сохранённые ответы."""
    if demo:
        saved = json.loads((data_dir / "demo_responses.json").read_text(encoding="utf-8"))
        return lambda name, _text: saved[name]

    import anthropic  # нужен только для живого режима
    client = anthropic.Anthropic()
    system = SYSTEM_PROMPT.format(catalog=catalog_text)
    today = date.today()
    return lambda _name, text: ask_claude(client, system, text, today)


def main(data_dir: Path, out_dir: Path, demo: bool) -> None:
    catalog_rows = read_csv(data_dir / "catalog.csv")
    catalog = {r["sku"]: r for r in catalog_rows}
    catalog_text = "\n".join(f"{r['sku']}; {r['name']}; {r['unit']}" for r in catalog_rows)
    extract = make_extractor(demo, data_dir, catalog_text)

    good, review = [], []
    for path in sorted((data_dir / "messages").glob("*.txt")):
        try:
            rows = check(extract(path.name, path.read_text(encoding="utf-8")), catalog, path.name)
        except Exception as e:  # одна плохая заявка не должна ронять весь разбор
            if getattr(e, "status_code", None) in AUTH_ERRORS:
                raise PermissionError("ключ API не подходит") from e
            rows = [Row(path.name, "ошибка", "", "", "", "", "", "", f"не разобрано: {e}")]
        for r in rows:
            (review if r.problems or r.type != "заказ" else good).append(r)

    write_rows(good, out_dir / "zakazy.csv")
    write_rows(review, out_dir / "na_proverku.csv")
    print(f"{'ДЕМО-режим, ' if demo else ''}модель: {MODEL}")
    print(f"Готовых строк заказа: {len(good)}, на проверку человеку: {len(review)}")
    for r in review:
        print(f"  - {r.source} [{r.type}] {r.name}: {r.problems or 'не заказ'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    here = Path(__file__).parent
    is_demo = "--demo" in sys.argv
    if not is_demo and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Нет ANTHROPIC_API_KEY. Задайте ключ или запустите с --demo.")
    try:
        main(here / "data", here / "out", is_demo)
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"Ошибка: {e}")
