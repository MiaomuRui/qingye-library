"""本机课程库初始化。只向空演示库写入一次合成数据，重复启动保留用户操作。"""

import json
import secrets
import random
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url
from config import settings, DEMO_DB
from dependencies import password_context

ROOT = Path(__file__).resolve().parent
ACCOUNTS = ROOT / ".local" / "accounts.json"
SEED = 20261214
CATEGORIES = "文学 散文 科幻 自然 城市 生活 旅行 随笔 小说 艺术 历史 地理 科学 技术 教育 建筑 设计 经济".split()
NAMES = ["admin", "desk1", "desk2", "reader001", "reader002", "reader003"]


def credentials():
    """生成本机独立密码，初始化中断时复用原密码文件。"""
    ACCOUNTS.parent.mkdir(parents=True, exist_ok=True)
    if not ACCOUNTS.exists():
        with ACCOUNTS.open("x", encoding="utf-8") as out:
            json.dump(
                {name: secrets.token_urlsafe(12) for name in NAMES}, out, indent=2
            )
    return json.loads(ACCOUNTS.read_text(encoding="utf-8"))


def seed(db):
    """在 db 的单个事务内创建课程样本，历史时间相对于初始化日。"""
    sql = db.exec_driver_sql
    rng = random.Random(SEED)
    now = sql("SELECT UTC_TIMESTAMP(6)").scalar_one()
    today = (now + timedelta(hours=8)).date()
    passwords = credentials()
    users = []
    for i in range(1, 304):
        login = NAMES[i - 1] if i <= 3 else f"reader{i - 3:03}"
        role = "admin" if i == 1 else "librarian" if i <= 3 else "reader"
        name = (
            ["系统管理员", "林馆员", "周馆员", "陈一诺", "许清和", "方予安"][i - 1]
            if i <= 6
            else f"读者{i - 3:03}"
        )
        card = f"S{i:03}" if i <= 3 else f"R{i - 3:04}"
        hashed = password_context.hash(
            passwords[login] if login in passwords else secrets.token_urlsafe(32)
        )
        users.append(
            (i, login, name, role, hashed, card, now - timedelta(days=700 - i))
        )
    sql(
        "INSERT INTO users(id,username,name,role,password_hash,card_no,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        users,
    )
    sql(
        "INSERT INTO categories(id,name) VALUES (%s,%s)", list(enumerate(CATEGORIES, 1))
    )
    originals = []
    for i in range(1, 13):
        root = ElementTree.parse(
            ROOT.parent / "frontend/public/covers" / f"book-{i}.svg"
        )
        _, title, author = [
            e.text for e in root.findall(".//{http://www.w3.org/2000/svg}text")
        ]
        originals.append((title, author.removesuffix(" 著")))
    authors = [a for _, a in originals] + [
        f"{'沈陆林程周徐韩顾宋苏张叶'[i % 12]}{'川宁清北夏木南遥雨子嘉悦思言云舒'[i // 12]}之"
        for i in range(188)
    ]
    authors[-1] = authors[-2]
    sql(
        "INSERT INTO authors(id,name,note) VALUES (%s,%s,%s)",
        [(i, a, f"课程样本作者 {i}") for i, a in enumerate(authors, 1)],
    )
    copies, books, relations, files = [], [], [], {}
    series = "阅读札记 观察笔记 问题与方法 通识讲义 田野记录 探索之路 入门手册 城市课堂 研究小史 知识地图".split()
    for i in range(1, 501):
        cat = (i - 1) % 18 + 1
        category = CATEGORIES[cat - 1] if i != 500 else None
        title = (
            originals[i - 1][0]
            if i <= 12
            else f"{category or '综合'}{series[((i - 1) // 18) % 10]} · 第{(i - 1) // 180 + 1}辑"
        )
        by = [(i - 1) % 200 + 1]
        if i > 12 and i % 5 == 0:
            by.append((i + 6) % 200 + 1)
        relations.extend((i, a, j) for j, a in enumerate(by, 1))
        path = f"book-{i}.txt" if i <= 3 else None
        if path:
            content = (ROOT / "resources/books" / path).read_bytes()
            files[i] = (
                sha256(content).hexdigest(),
                len(content.decode("utf-8-sig").replace("\r\n", "\n")),
            )
        prefix = f"97870000{i:04}"
        isbn = prefix + str(
            -sum(int(n) * (1 if k % 2 == 0 else 3) for k, n in enumerate(prefix)) % 10
        )
        stamp = now - timedelta(days=410 + i // 4, minutes=i)
        desc = (
            content.decode("utf-8-sig").split("\n\n")[2][:150]
            if path
            else f"青叶书房课程馆藏样本，{category or '综合'}专题。"
        )
        books.append(
            (
                i,
                title,
                rng.randrange(16, 90),
                "、".join(authors[a - 1] for a in by),
                category,
                cat if category else None,
                desc,
                f"/covers/book-{i}.svg" if i <= 12 else "",
                stamp,
                stamp,
                isbn,
                "青叶课程文库",
                "第1版",
                title + ".txt" if path else None,
                "TXT" if path else None,
                len(content) if path else None,
                path,
                files[i][0] if path else None,
            )
        )
        for _ in range({1: 1, 2: 2, 3: 0}.get(i, 4 if i <= 9 else 3)):
            cid = len(copies) + 1
            copies.append(
                (
                    cid,
                    i,
                    f"BK{cid:04}",
                    f"{(i - 1) // 100 + 1} 层 · {chr(65 + (i - 1) % 8)} 区 {(i - 1) % 20 + 1:02} 架",
                    stamp,
                )
            )
    sql(
        """INSERT INTO books(id,name,price,author,category,category_id,description,cover,created_at,published_at,isbn,publisher,edition,
        file_name,file_format,file_size,file_path,file_hash,published) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1)""",
        books,
    )
    sql(
        "INSERT INTO book_authors(book_id,author_id,author_order) VALUES (%s,%s,%s)",
        relations,
    )
    sql(
        "INSERT INTO book_copies(id,book_id,barcode,location,acquired_at) VALUES (%s,%s,%s,%s,%s)",
        copies,
    )
    policy = sql(
        "SELECT id FROM loan_policies ORDER BY effective_at LIMIT 1"
    ).scalar_one()
    loans, fines = [], []
    for i in range(10000):
        wave, index = divmod(i, 990)
        if wave < 10:
            cid = 101 + (index + wave * 37) % 1390
            uid = 7 + (index + wave * 31) % 297
            start = now - timedelta(days=371 - wave * 35, hours=index % 18)
            duration = 31 + index % 3 if index < 20 else rng.randint(3, 28)
            end = start + timedelta(days=duration)
        else:
            cid = [2, 4, 5, 6, 7, *range(9, 104)][index]
            uid = 4 if index == 0 else index + 6
            start = now - timedelta(
                days=38
                if index == 1
                else 31 + index % 9
                if index % 13 == 7
                else index % 30
            )
            end = None
        due = (start + timedelta(hours=8)).date() + timedelta(days=30)
        loans.append(
            (
                i + 1,
                uid,
                cid,
                policy,
                start,
                due,
                end,
                2,
                3 if end else None,
                str(UUID(int=rng.getrandbits(128), version=4)),
            )
        )
        if end and duration > 30:
            paid = end + timedelta(hours=2) if index % 3 else None
            fines.append(
                (
                    i + 1,
                    duration - 30,
                    (duration - 30) / 2,
                    end,
                    paid,
                    3 if paid else None,
                    f"DEMO-{i + 1}" if paid else None,
                )
            )
    sql(
        """INSERT INTO loans(id,user_id,copy_id,policy_id,borrowed_at,due_date,returned_at,issued_by,returned_by,request_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        loans,
    )
    sql(
        "UPDATE book_copies c JOIN loans l ON l.active_copy_id=c.id SET c.status='LOANED'"
    )
    sql("UPDATE book_copies SET status='REPAIR' WHERE id BETWEEN 1491 AND 1495")
    sql(
        "INSERT INTO fines(loan_id,overdue_days,amount,assessed_at,paid_at,paid_by,receipt_no) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        fines,
    )
    history = []
    for i in range(497):
        start = now - timedelta(days=15 + (i // 4) * 3, hours=i % 4)
        expired = i % 4 == 0
        history.append(
            (
                5,
                7 + i % 297,
                8 if expired else None,
                "EXPIRED" if expired else "CANCELLED",
                start,
                start if expired else None,
                start + timedelta(days=2) if expired else None,
                start + timedelta(days=2 if expired else 1),
            )
        )
    sql(
        "INSERT INTO reservations(book_id,user_id,copy_id,status,requested_at,held_at,expires_at,closed_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
        history,
    )
    sql(
        "INSERT INTO reservations(book_id,user_id,requested_at) VALUES (4,5,UTC_TIMESTAMP()-INTERVAL 2 HOUR),(4,6,UTC_TIMESTAMP()-INTERVAL 1 HOUR),(5,4,UTC_TIMESTAMP())"
    )
    sql("CALL sp_expire_reservations(5)")
    sql(
        "INSERT INTO reviews(user_id,book_id,rating,body,created_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s)",
        [
            (
                7 + i % 297,
                1 + i % 500,
                rng.randint(2, 5),
                None,
                now - timedelta(days=i % 75),
                now - timedelta(days=i % 75),
            )
            for i in range(1000)
        ],
    )
    sql(
        "INSERT INTO reading_records(user_id,book_id,file_hash,position,started_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s)",
        [
            (
                4 + i % 300,
                1 + i % 3,
                files[1 + i % 3][0],
                rng.randrange(files[1 + i % 3][1]),
                now - timedelta(hours=i + 1),
                now - timedelta(hours=i + 1, minutes=-5),
            )
            for i in range(2000)
        ],
    )
    sql(
        "INSERT INTO favorites(user_id,book_id,created_at) VALUES (4,1,UTC_TIMESTAMP()),(4,2,UTC_TIMESTAMP()),(5,4,UTC_TIMESTAMP())"
    )
    for table, size in [
        ("books", 500),
        ("book_copies", 1500),
        ("loans", 10000),
        ("reservations", 500),
        ("fines", 200),
        ("reviews", 1000),
        ("reading_records", 2000),
    ]:
        if sql(f"SELECT COUNT(*) FROM {table}").scalar_one() != size:
            raise RuntimeError(f"{table} 样本规模异常，事务回滚")
    print(f"已生成课程样本，种子 {SEED}，基准日期 {today}")


def main():
    """仅准备本机固定名称的独立演示库，保留已有业务资料。"""
    url = make_url(settings.DATABASE_URL).set(drivername="mysql+pymysql")
    if not settings.QINGYE_DEMO or url.database != DEMO_DB:
        raise RuntimeError("请先设置 QINGYE_DEMO=1")
    with create_engine(url.set(database="information_schema")).connect() as conn:
        conn.exec_driver_sql(
            "CREATE DATABASE IF NOT EXISTS qingye_course_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    with create_engine(url, isolation_level="READ COMMITTED").begin() as conn:
        if conn.exec_driver_sql(
            "SELECT EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM books)"
        ).scalar_one():
            print("演示库已有资料，保留现有数据和密码。")
        else:
            seed(conn)
    print("本机演示登录文件", ACCOUNTS)


if __name__ == "__main__":
    main()
