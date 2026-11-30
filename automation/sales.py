"""Consolidate order lines without double-counting overlapping exports."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .common import InputError, MONEY, Report, Table, integer, iso_date, issue, money, read_rows, required, text

COLS = ["order_id", "line_id", "date", "sku", "product", "quantity", "unit_price"]


def build(folder: Path) -> Report:
    paths = sorted(p for p in folder.rglob("*")
                   if p.is_file() and p.suffix.lower() in {".csv", ".xlsx"} and not p.name.startswith("~$"))
    if not paths:
        raise InputError("Во входной папке нет CSV/XLSX")
    groups = defaultdict(list)
    issues, invalid_keys = [], set()
    total = 0
    for path in paths:
        for raw in read_rows(path, COLS):
            total += 1
            key = (text(raw["order_id"]), text(raw["line_id"]))
            try:
                row = [required(raw["order_id"], "order_id"), required(raw["line_id"], "line_id"),
                       iso_date(raw["date"]), required(raw["sku"], "sku"), required(raw["product"], "product"),
                       integer(raw["quantity"], "quantity", 1), money(raw["unit_price"], "unit_price")]
                groups[key].append((row, raw))
            except InputError as exc:
                issues.append(issue(raw, str(exc)))
                if all(key):
                    invalid_keys.add(key)
    accepted, duplicates = [], []
    for key, entries in sorted(groups.items()):
        variants = {tuple(row) for row, _ in entries}
        if key in invalid_keys or len(variants) > 1:
            for _, raw in entries:
                issues.append(issue(raw, "Конфликт строк с одним order_id + line_id; вся группа исключена"))
            continue
        row, source = entries[0]
        accepted.append(row + [row[5] * row[6], source["_source"], source["_row"]])
        for _, raw in entries[1:]:
            duplicates.append([raw["_source"], raw["_row"], *key, source["_source"], source["_row"]])
    monthly, products = {}, {}
    for row in accepted:
        month = row[2].strftime("%Y-%m")
        item = monthly.setdefault(month, {"orders": set(), "units": 0, "revenue": Decimal(0)})
        item["orders"].add(row[0]); item["units"] += row[5]; item["revenue"] += row[7]
        product = products.setdefault(row[3], {"names": set(), "units": 0, "revenue": Decimal(0)})
        product["names"].add(row[4]); product["units"] += row[5]; product["revenue"] += row[7]
    revenue = sum((r[7] for r in accepted), Decimal(0))
    return Report("Свод продаж из нескольких файлов", "Учёт по уникальной паре order_id + line_id. Валюта: RUB.",
        {"Исходных строк": total, "Принято строк": len(accepted), "Повторных строк": len(duplicates),
         "На проверку": len(issues), "Заказов": len({r[0] for r in accepted}), "Выручка, ₽": revenue},
        [Table("По месяцам", ["Месяц", "Заказов", "Продано, шт.", "Выручка, ₽"],
               [[m, len(v["orders"]), v["units"], v["revenue"]] for m, v in sorted(monthly.items())], {3: MONEY}),
         Table("По товарам", ["Артикул", "Название", "Продано, шт.", "Выручка, ₽"],
               [[k, " / ".join(sorted(v["names"])), v["units"], v["revenue"]] for k, v in sorted(products.items(), key=lambda p: (-p[1]["revenue"], p[0]))], {3: MONEY}),
         Table("Продажи", ["Заказ", "Строка заказа", "Дата", "Артикул", "Товар", "Количество", "Цена, ₽", "Сумма, ₽", "Файл", "Строка файла"], accepted, {2: "dd.mm.yyyy", 6: MONEY, 7: MONEY}),
         Table("Повторы", ["Файл", "Строка файла", "Заказ", "Строка заказа", "Сохранён из файла", "Сохранён из строки"], duplicates)],
        issues, "2457C5", ["Повтор одного заказа в разных месяцах учитывается в числе заказов каждого месяца.",
        "Возвраты и отрицательные количества не входят в этот формат. Конфликтные ключи требуют исправления и повторного запуска."])
