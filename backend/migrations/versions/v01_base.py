"""新库创建原始四表，旧库校验字段后接管版本。"""

from alembic import op
from sqlalchemy import inspect

revision = "01_bookmgr"
down_revision = None

SCHEMA = {
    "users": """id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(60) NOT NULL UNIQUE,
        name VARCHAR(60) NOT NULL, role VARCHAR(20) NOT NULL, password_hash VARCHAR(255) NOT NULL""",
    "books": """id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100) NOT NULL, price FLOAT NOT NULL,
        author VARCHAR(60), category VARCHAR(40), description VARCHAR(3000), cover VARCHAR(500) NOT NULL,
        created_at DATETIME NOT NULL, published_at DATETIME, published BOOLEAN NOT NULL DEFAULT 0,
        file_name VARCHAR(255), file_format VARCHAR(10), file_size INT, file_path VARCHAR(255), INDEX ix_books_name(name)""",
    "auth_sessions": """jti VARCHAR(32) PRIMARY KEY, user_id INT NOT NULL, expires_at DATETIME NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE""",
    "favorites": """user_id INT NOT NULL, book_id INT NOT NULL, PRIMARY KEY(user_id,book_id),
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE""",
}


def upgrade():
    """只接受空库或完整的原始表结构。"""
    conn = op.get_bind()
    inspector = inspect(conn)
    existing = set(inspector.get_table_names()) - {"alembic_version"}
    if existing and existing != set(SCHEMA):
        raise RuntimeError("当前库表清单与 bookmgr 基线不符，请核对连接")
    for name, fields in SCHEMA.items():
        if existing:
            actual = {c["name"] for c in inspector.get_columns(name)}
            if any(
                col not in actual
                for col in {
                    "users": ["id", "username", "role", "password_hash", "name"],
                    "books": [
                        "id",
                        "name",
                        "author",
                        "category",
                        "price",
                        "file_path",
                        "published",
                        "created_at",
                    ],
                    "auth_sessions": ["jti", "user_id", "expires_at"],
                    "favorites": ["user_id", "book_id"],
                }[name]
            ):
                raise RuntimeError(f"{name} 的字段与原始模型不符")
        else:
            conn.exec_driver_sql(
                f"CREATE TABLE {name} ({fields}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
            )


def downgrade():
    """禁止误删接管的用户库。"""
    raise RuntimeError("基线包含业务数据，请使用升级前的备份恢复")
