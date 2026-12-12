"""示例系统的合成数据：固定随机种子，旧库和新库写入完全相同的行。

新库只写入它的建表脚本里存在的表，所以迁移脚本漏掉的表在新库里就是缺的。
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SEED = 20261211
DEMO_TODAY = date(2026, 12, 15)

CITIES = ["盐城", "南京", "苏州", "无锡"]
BRANCHES = [
    (1, "城东分馆", "盐城", "2015-03-01"),
    (2, "湖滨分馆", "南京", "2016-09-18"),
    (3, "园区分馆", "苏州", "2018-05-20"),
    (4, "梁溪分馆", "无锡", "2019-11-02"),
]
CATEGORIES = [
    ("fiction", "小说", 1),
    ("history", "历史", 2),
    ("science", "科普", 3),
    ("children", "少儿", 4),
    ("tech", "技术", 5),
]
ADJECTIVES = ["沉默的", "遥远的", "蓝色的", "最后的", "温柔的", "深夜的", "北方的", "漫长的"]
NOUNS = ["海岸", "图书馆", "星图", "河流", "灯塔", "花园", "城市", "旅人"]
SURNAMES = ["林", "陈", "周", "吴", "郑", "孙", "何", "顾", "沈", "陆"]
GIVEN = ["清", "远", "舟", "禾", "安", "宁", "川", "言", "知", "遥", "白", "朔"]


def _date_between(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


def generate() -> dict[str, list[tuple]]:
    rng = random.Random(SEED)
    rows: dict[str, list[tuple]] = {
        "branches": list(BRANCHES),
        "categories": list(CATEGORIES),
    }

    books = []
    for book_id in range(1, 41):
        title = rng.choice(ADJECTIVES) + rng.choice(NOUNS)
        author = rng.choice(SURNAMES) + rng.choice(GIVEN) + rng.choice(GIVEN)
        category = CATEGORIES[rng.randrange(len(CATEGORIES))][0]
        published = _date_between(rng, date(2005, 1, 1), date(2024, 12, 31)).isoformat()
        price = f"{rng.choice([19, 25, 29, 32, 36, 39, 42, 45, 48, 52, 58, 68]) + rng.choice([0.0, 0.5, 0.8]):.2f}"
        books.append((book_id, title, author, category, published, price))
    rows["books"] = books

    stock = []
    for book_id in range(1, 41):
        for branch_id in sorted(rng.sample([1, 2, 3, 4], rng.randint(1, 4))):
            stock.append((book_id, branch_id, rng.randint(0, 8)))
    rows["stock"] = stock

    readers = []
    for reader_id in range(1, 31):
        city = CITIES[(reader_id - 1) % 4] if reader_id <= 12 else rng.choice(CITIES)
        name = rng.choice(SURNAMES) + rng.choice(GIVEN) + rng.choice(GIVEN)
        phone = f"199{rng.randint(0, 99_999_999):08d}"
        email = f"reader{reader_id:03d}@example.com"
        joined = _date_between(rng, date(2020, 1, 1), date(2026, 11, 30)).isoformat()
        readers.append((reader_id, name, city, rng.randint(1, 3), phone, email, joined))
    rows["readers"] = readers

    loans = []
    # 第 1 条固定：未归还、尚未逾期，到期日 2026-12-20
    loans.append((1, 3, 1, 1, "2026-11-20", "2026-12-20", None, "0.00"))
    for loan_id in range(2, 81):
        loan_date = _date_between(rng, date(2026, 6, 1), DEMO_TODAY - timedelta(days=1))
        due_date = loan_date + timedelta(days=30)
        returned = None
        if rng.random() < 0.6:
            back = loan_date + timedelta(days=rng.randint(3, 40))
            if back < DEMO_TODAY:
                returned = back.isoformat()
        fee = rng.choice(["0.00", "0.00", "0.00", "1.50", "2.00", "3.50"])
        loans.append((loan_id, rng.randint(1, 40), rng.randint(1, 30), rng.randint(1, 4),
                      loan_date.isoformat(), due_date.isoformat(), returned, fee))
    rows["loans"] = loans

    penalties = []
    for loan in loans:
        due = date.fromisoformat(loan[5])
        if loan[6] is None and due < DEMO_TODAY:
            days = (DEMO_TODAY - due).days
            penalties.append((loan[0], days, f"{days * 0.5:.2f}"))
    rows["loan_penalty"] = penalties

    snapshots = []
    for month in ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]:
        in_month = [l for l in loans if l[4].startswith(month)]
        fee_total = sum(float(l[7]) for l in in_month)
        new_readers = sum(1 for r in readers if r[6].startswith(month))
        snapshots.append((month, len(in_month), f"{fee_total:.2f}", new_readers))
    rows["report_snapshot"] = snapshots
    return rows


def build(db_path: Path, schema_path: Path) -> list[str]:
    """按建表脚本建库并写入合成数据，返回实际建出的表名。"""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(Path(schema_path).read_text(encoding="utf-8"))
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        for table, data in generate().items():
            if table not in tables or not data:
                continue
            marks = ", ".join("?" * len(data[0]))
            conn.executemany(f"INSERT INTO {table} VALUES ({marks})", data)
        conn.commit()
        return tables
    finally:
        conn.close()


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    out = here / "data"
    print("old:", build(out / "old.db", here / "old_service" / "schema.sql"))
    print("new:", build(out / "new.db", here / "new_service" / "migrations" / "001_init.sql"))
