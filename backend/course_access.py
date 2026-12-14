"""准备仅能访问本机课程库的业务和实验账号，安装身份只供迁移使用。"""

import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from sqlalchemy import create_engine, make_url
from config import DEMO_DB, settings, source_url

LOCAL = Path(__file__).parent / ".local"
VAULT = LOCAL / "mysql-roles.json"
OBJECTS = LOCAL / "object-catalog.json"
APP = "qy_course_app"
LAB = "qy_course_read"
WRITE = {
    "books": "INSERT,UPDATE",
    "users": "INSERT,UPDATE",
    "auth_sessions": "INSERT,DELETE",
    "favorites": "INSERT,UPDATE,DELETE",
    "categories": "INSERT,UPDATE",
    "authors": "INSERT,UPDATE",
    "book_authors": "INSERT,DELETE",
    "book_copies": "INSERT,UPDATE",
    "loan_policies": "INSERT",
    "fines": "UPDATE (paid_at,paid_by,receipt_no)",
    "notifications": "UPDATE (read_at)",
    "reviews": "INSERT,UPDATE",
    "reading_records": "INSERT,UPDATE",
    "operation_logs": "INSERT",
}
READ_TABLES = (
    "books",
    "authors",
    "categories",
    "book_authors",
    "book_copies",
    "loans",
    "loan_policies",
    "reservations",
    "fines",
    "reviews",
    "reading_records",
    "operation_logs",
)
APP_TABLES = (
    *READ_TABLES,
    "users",
    "notifications",
    "auth_sessions",
    "favorites",
    "v_book_inventory",
    "v_current_loans",
    "v_monthly_statistics",
    "v_overdue_loans",
    "v_popular_books",
    "v_reader_statistics",
)
ROUTINES = {
    "FUNCTION": ("fn_calculate_fine", "fn_overdue_days"),
    "PROCEDURE": (
        "sp_borrow_book",
        "sp_expire_reservations",
        "sp_renew_book",
        "sp_reserve_book",
        "sp_return_book",
    ),
}


def setup_access():
    """为本机演示进程设置最小权限连接，保留其他 MySQL 账户原样。"""
    url = make_url(settings.DATABASE_URL).set(drivername="mysql+pymysql")
    if (
        not settings.QINGYE_DEMO
        or url.database != DEMO_DB
        or url.host not in ("127.0.0.1", "localhost", "::1")
    ):
        raise RuntimeError("只允许为本机独立演示库初始化权限")
    LOCAL.mkdir(exist_ok=True)
    host = "::1" if url.host == "::1" else "127.0.0.1"
    with create_engine(url, hide_parameters=True).connect() as db:
        sql = db.exec_driver_sql
        existing = set(
            sql(
                "SELECT User FROM mysql.user WHERE User IN (%s,%s) AND Host=%s",
                (APP, LAB, host),
            ).scalars()
        )
        if not VAULT.exists():
            if existing:
                raise RuntimeError("本机存在同名 MySQL 账号，请核实课程库的本地凭据")
            with VAULT.open("x", encoding="utf-8") as file:
                json.dump(
                    {name: secrets.token_urlsafe(32) + "!aA1" for name in (APP, LAB)},
                    file,
                )
        keys = json.loads(VAULT.read_text(encoding="utf-8"))
        for name in (APP, LAB):
            if name not in existing:
                sql("CREATE USER %s@%s IDENTIFIED BY %s", (name, host, keys[name]))
            with create_engine(
                url.set(
                    username=name,
                    password=keys[name],
                    host=host,
                    database="information_schema",
                ),
                hide_parameters=True,
            ).connect() as check:
                if (
                    check.exec_driver_sql("SELECT CURRENT_USER()").scalar_one()
                    != name + "@" + host
                ):
                    raise RuntimeError("未连接到预期的课程库账号")
        for table in READ_TABLES:
            sql(f"GRANT SELECT ON `{DEMO_DB}`.`{table}` TO %s@%s", (LAB, host))
        sql(
            f"GRANT SELECT (id,role,created_at) ON `{DEMO_DB}`.users TO %s@%s",
            (LAB, host),
        )
        sql(
            f"GRANT SELECT (user_id,read_at) ON `{DEMO_DB}`.notifications TO %s@%s",
            (LAB, host),
        )
        for table in APP_TABLES:
            access = "SELECT" + ("," + WRITE[table] if table in WRITE else "")
            sql(f"GRANT {access} ON `{DEMO_DB}`.`{table}` TO %s@%s", (APP, host))
        for kind, names in ROUTINES.items():
            for name in names:
                sql(
                    f"GRANT EXECUTE ON {kind} `{DEMO_DB}`.`{name}` TO %s@%s",
                    (APP, host),
                )
        # 不给业务账号授予 EVENT 或 TRIGGER 权限，启动时只保留对象名称。
        objects = sql("""SELECT 'TRIGGER' kind,trigger_name name FROM information_schema.triggers WHERE trigger_schema=DATABASE()
            UNION ALL SELECT 'EVENT',event_name FROM information_schema.events WHERE event_schema=DATABASE() ORDER BY kind,name""").mappings()
        OBJECTS.write_text(
            json.dumps(
                {
                    "captured_at": datetime.now(UTC).isoformat(),
                    "objects": [dict(r) for r in objects],
                }
            ),
            encoding="utf-8",
        )
    os.environ["DATABASE_URL"] = source_url.set(
        host=host, username=APP, password=keys[APP]
    ).render_as_string(hide_password=False)
    os.environ["QINGYE_LAB_URL"] = (
        make_url(settings.DATABASE_URL)
        .set(host=host, username=LAB, password=keys[LAB])
        .render_as_string(hide_password=False)
    )
