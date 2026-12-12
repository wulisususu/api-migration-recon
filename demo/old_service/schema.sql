-- 旧库表结构（社区图书借阅系统）
CREATE TABLE branches (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    opened_on TEXT NOT NULL
);

CREATE TABLE categories (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sort INTEGER NOT NULL
);

CREATE TABLE books (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    author_name TEXT NOT NULL,
    category TEXT NOT NULL REFERENCES categories(code),
    publish_date TEXT NOT NULL,
    price TEXT NOT NULL
);

CREATE TABLE stock (
    book_id INTEGER NOT NULL REFERENCES books(id),
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    qty INTEGER NOT NULL,
    PRIMARY KEY (book_id, branch_id)
);

CREATE TABLE readers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    member_level INTEGER NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL,
    joined_on TEXT NOT NULL
);

CREATE TABLE loans (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id),
    reader_id INTEGER NOT NULL REFERENCES readers(id),
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    loan_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    return_date TEXT,
    fee TEXT NOT NULL
);

-- 每晚由批处理按当天日期重算的逾期罚金
CREATE TABLE loan_penalty (
    loan_id INTEGER PRIMARY KEY REFERENCES loans(id),
    days_overdue INTEGER NOT NULL,
    amount TEXT NOT NULL
);

-- 月度报表快照，每月 1 日生成
CREATE TABLE report_snapshot (
    month TEXT PRIMARY KEY,
    loan_count INTEGER NOT NULL,
    fee_total TEXT NOT NULL,
    new_readers INTEGER NOT NULL
);
