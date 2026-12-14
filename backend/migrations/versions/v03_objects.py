"""安装流通存储程序、报表、触发器和定时任务。"""

from pathlib import Path
from alembic import op

revision = "03_objects"
down_revision = "02_circulation"


def upgrade():
    """每个对象作为一条语句发送，保留过程内的分号。"""
    db = op.get_bind()
    db.exec_driver_sql("SET time_zone='+08:00'")
    for name in ("circulation", "analytics"):
        path = Path(__file__).resolve().parents[1] / (name + ".sql")
        for statement in path.read_text(encoding="utf-8").split("-- next"):
            db.exec_driver_sql(
                statement.strip(), execution_options={"no_parameters": True}
            )


def downgrade():
    """保护运行中的借还操作。"""
    raise RuntimeError("回退前请暂停流通业务，并使用迁移前备份")
