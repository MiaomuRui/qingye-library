"""增加馆藏和流通表，按版本保留原有书目与账号。"""

from hashlib import sha256
from pathlib import Path
from alembic import op
from sqlalchemy import inspect, text

revision = "02_circulation"
down_revision = "01_bookmgr"
ROOT = Path(__file__).resolve().parents[2]


def upgrade():
    """按依赖顺序创建业务表，校验原价格精度并关联目录资料。"""
    db = op.get_bind()
    sql = db.exec_driver_sql
    if sql(
        "SELECT COUNT(*) FROM books WHERE price < 0 OR price >= 100000000 OR ABS(price-ROUND(price,2))>0.0001"
    ).scalar():
        raise RuntimeError("书目中有价格超出目标精度，请先核对")
    if sql(
        "SELECT COUNT(*) FROM users WHERE role NOT IN ('reader','admin','librarian')"
    ).scalar():
        raise RuntimeError("存在未识别的用户角色")
    for stmt in (
        (ROOT / "migrations/tables.sql").read_text(encoding="utf-8").split("-- next")
    ):
        sql(stmt.strip())

    def add(table, key, clause):
        """按 table 的 key 列检查后执行 clause，兼容 DDL 中断后重试。"""
        if key not in {c["name"] for c in inspect(db).get_columns(table)}:
            sql(f"ALTER TABLE {table} {clause}")

    add(
        "users",
        "card_no",
        """ADD card_no VARCHAR(32) UNIQUE, ADD status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
        ADD created_at DATETIME(6), ADD closed_at DATETIME(6),
        ADD CHECK(status IN ('ACTIVE','FROZEN','CLOSED')), ADD CHECK(role IN ('reader','admin','librarian'))""",
    )
    sql(
        "UPDATE users SET card_no=CONCAT('R',LPAD(id,GREATEST(8,LENGTH(id)),'0')) WHERE card_no IS NULL"
    )
    sql("ALTER TABLE users MODIFY card_no VARCHAR(32) NOT NULL")
    add("favorites", "created_at", "ADD created_at DATETIME(6) NULL")
    add(
        "books",
        "archived_at",
        """MODIFY price DECIMAL(10,2) NOT NULL, ADD CHECK(price>=0),
        ADD isbn CHAR(13) UNIQUE, ADD category_id INT, ADD publisher VARCHAR(120), ADD edition VARCHAR(40),
        ADD publication_date DATE, ADD archived_at DATETIME(6), ADD file_hash CHAR(64),
        ADD FOREIGN KEY(category_id) REFERENCES categories(id)""",
    )
    sql(
        "INSERT INTO categories(name) SELECT DISTINCT TRIM(category) FROM books WHERE TRIM(category)<>'' ON DUPLICATE KEY UPDATE name=categories.name"
    )
    sql(
        "UPDATE books b JOIN categories c ON c.name=TRIM(b.category) SET b.category_id=c.id WHERE b.category_id IS NULL"
    )
    sql(
        "INSERT INTO authors(name) SELECT DISTINCT TRIM(b.author) FROM books b WHERE TRIM(b.author)<>'' AND NOT EXISTS (SELECT 1 FROM authors a WHERE a.name=TRIM(b.author))"
    )
    sql("""INSERT INTO book_authors(book_id,author_id,author_order)
        SELECT b.id,MIN(a.id),1 FROM books b JOIN authors a ON a.name=TRIM(b.author)
        WHERE NOT EXISTS(SELECT 1 FROM book_authors ba WHERE ba.book_id=b.id) GROUP BY b.id""")
    base = (ROOT / "resources/books").resolve()
    for key, path in sql(
        "SELECT id,file_path FROM books WHERE file_path IS NOT NULL AND file_hash IS NULL"
    ).all():
        file = (base / path).resolve()
        if not file.is_relative_to(base) or not file.is_file():
            raise RuntimeError(f"书目 {key} 附件路径无效")
        db.execute(
            text("UPDATE books SET file_hash=:h WHERE id=:i"),
            {"i": key, "h": sha256(file.read_bytes()).hexdigest()},
        )
    sql(
        "INSERT INTO loan_policies(effective_at) SELECT '2000-01-01' WHERE NOT EXISTS (SELECT 1 FROM loan_policies)"
    )


def downgrade():
    """含流通历史的库只能从经过确认的备份恢复。"""
    raise RuntimeError("禁止自动删除业务历史")
