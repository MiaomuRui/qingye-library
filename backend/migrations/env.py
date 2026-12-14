"""用现有连接参数执行 MySQL 在线迁移。"""

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from config import settings

engine = create_engine(make_url(settings.DATABASE_URL).set(drivername="mysql+pymysql"))
with engine.connect() as conn:
    context.configure(connection=conn, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()
