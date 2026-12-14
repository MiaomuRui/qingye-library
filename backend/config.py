"""读取部署参数，隔离课程演示库与正常书房。"""

import hashlib
from sqlalchemy.engine import make_url
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    """
    它会自动从环境变量中读取配置，名字必须和变量名一致
    """

    SECRET_KEY: str
    ALGORITHM: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int

    DATABASE_URL: str
    ALLOW_ORIGINS: List[str]
    QINGYE_DEMO: bool = False
    QINGYE_LAB_URL: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


DEMO_DB = "qingye_course_demo"
settings = Settings()
source_url = make_url(settings.DATABASE_URL)
if settings.QINGYE_DEMO:
    if (
        source_url.host not in ("localhost", "127.0.0.1", "::1")
        or source_url.database == DEMO_DB
    ):
        raise RuntimeError("演示模式要求本机 MySQL，且原库与演示库名称不同")
    settings.DATABASE_URL = source_url.set(database=DEMO_DB).render_as_string(
        hide_password=False
    )
    settings.SECRET_KEY = hashlib.sha256(
        (settings.SECRET_KEY + ":demo").encode()
    ).hexdigest()
if settings.QINGYE_LAB_URL:
    target = make_url(settings.DATABASE_URL)
    lab = make_url(settings.QINGYE_LAB_URL)
    if (lab.host, lab.port, lab.database) != (
        target.host,
        target.port,
        target.database,
    ):
        raise RuntimeError("实验连接与业务连接必须指向同一数据库")
