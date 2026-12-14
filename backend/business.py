"""课程业务的身份依赖、参数化查询、分页和事务响应。"""

from datetime import date, datetime, UTC, timedelta
from typing import Annotated
from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db, UserDB
from dependencies import get_current_user, require_admin, require_system
from schemas import ResponseModel

DB = Annotated[AsyncSession, Depends(get_db)]
Reader = Annotated[UserDB, Depends(get_current_user)]
Staff = Annotated[UserDB, Depends(require_admin)]
Admin = Annotated[UserDB, Depends(require_system)]
ok = ResponseModel.success


class Input(BaseModel):
    """拒绝额外参数和意外的身份字段。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Filters:
    """分页筛选，仅接受经过校验的范围。"""

    def __init__(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(15, ge=1, le=50),
        q: str = Query("", max_length=128),
        status: str = Query("", max_length=40),
        start: date | None = None,
        end: date | None = None,
    ):
        """page 和 page_size 控制页码大小，q、status、start、end 限定范围。"""
        if start and end and start > end:
            raise HTTPException(400, "起始日期不能晚于结束日期")
        self.page, self.size, self.q, self.status = page, page_size, q.strip(), status
        self.start = (
            datetime.combine(start, datetime.min.time()) - timedelta(hours=8)
            if start
            else None
        )
        self.end = (
            datetime.combine(end, datetime.min.time()) + timedelta(hours=16)
            if end
            else None
        )


Page = Annotated[Filters, Depends()]


async def run(db, sql, **params):
    """在 db 执行内部 SQL 模板 sql，值由 params 绑定。"""
    return await db.execute(text(sql), params)


def record(row):
    """将 row 中存储的 UTC 时刻标明时区，日期保持自然日。"""
    return {
        k: v.replace(tzinfo=UTC) if isinstance(v, datetime) else v
        for k, v in row.items()
    }


async def rows(db, sql, **params):
    """以字典列表返回 db 的 sql 和 params 查询结果。"""
    return [record(r) for r in (await run(db, sql, **params)).mappings()]


async def one(db, sql, **params):
    """提取 db 中由 sql 和 params 唯一定位的资源。"""
    row = (await run(db, sql, **params)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到对应记录，请核对编号")
    return record(row)


async def save(db, data=None):
    """在 db 完整提交写入后返回 data。"""
    await db.commit()
    return ok(data)


async def paged(db, filters, sql, order, search="", stamp="", **params):
    """将 filters 应用于 db 的只读 sql，order、search、stamp 均为后端列名，params 为绑定值。"""
    f = filters
    criteria = ["1"]
    if search and f.q:
        criteria.append(f"LOCATE(:keyword,CONCAT_WS(' ',{search}))>0")
        params["keyword"] = f.q
    if f.status:
        criteria.append("status=:state")
        params["state"] = f.status
    if stamp and f.start:
        criteria.append(f"{stamp}>=:date_from")
        params["date_from"] = f.start
    if stamp and f.end:
        criteria.append(f"{stamp}<:date_to")
        params["date_to"] = f.end
    source = f" FROM ({sql}) page_data WHERE " + " AND ".join(criteria)
    total = (await run(db, "SELECT COUNT(*)" + source, **params)).scalar_one()
    result = await rows(
        db,
        "SELECT *" + source + f" ORDER BY {order} LIMIT :size OFFSET :skip",
        **params,
        size=f.size,
        skip=(f.page - 1) * f.size,
    )
    return ok({"list": result, "total": total, "page": f.page, "page_size": f.size})
