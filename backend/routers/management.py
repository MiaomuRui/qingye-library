"""管理员维护分类、作者、账号权限和带生效时间的借阅规则。"""

from datetime import datetime, UTC
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import Field
from business import DB, Staff, Admin, Page, Input, one, rows, run, save, paged

router = APIRouter(tags=["系统管理"])


class Category(Input):
    name: str = Field(min_length=1, max_length=40)
    enabled: bool = True


class Author(Input):
    name: str = Field(min_length=1, max_length=60)
    note: str | None = Field(None, max_length=255)


class Account(Input):
    role: Literal["reader", "librarian", "admin"]
    status: Literal["ACTIVE", "FROZEN", "CLOSED"]


class Policy(Input):
    effective_at: datetime
    max_loans: int = Field(ge=1, le=100)
    loan_days: int = Field(ge=1, le=365)
    max_renewals: int = Field(ge=0, le=20)
    renew_days: int = Field(ge=1, le=365)
    hold_hours: int = Field(ge=1, le=720)
    fine_per_day: Decimal = Field(ge=0, max_digits=8, decimal_places=2)
    fine_cap: Decimal = Field(ge=0, max_digits=8, decimal_places=2)


@router.get("/categories")
async def categories(db: DB, user: Staff, f: Page):
    """馆员 user 在 db 按 f 查询分类及书目数。"""
    return await paged(
        db,
        f,
        """SELECT c.id,c.name,c.enabled,IF(c.enabled,'ACTIVE','DISABLED') status,COUNT(b.id) titles
        FROM categories c LEFT JOIN books b ON b.category_id=c.id AND b.archived_at IS NULL GROUP BY c.id""",
        "id DESC",
        "name",
    )


@router.post("/categories")
async def add_category(body: Category, db: DB, user: Staff):
    """馆员 user 按 body 在 db 增加分类。"""
    result = await run(
        db,
        "INSERT INTO categories(name,enabled) VALUES (:name,:enabled)",
        **body.model_dump(),
    )
    return await save(db, {"id": result.lastrowid})


@router.patch("/categories/{cid}")
async def update_category(cid: int, body: Category, db: DB, user: Staff):
    """馆员 user 按 body 更新 db 的 cid 和兼容名称。"""
    await one(db, "SELECT id FROM categories WHERE id=:id FOR UPDATE", id=cid)
    await run(
        db,
        "UPDATE categories SET name=:name,enabled=:enabled WHERE id=:id",
        id=cid,
        **body.model_dump(),
    )
    await run(
        db,
        "UPDATE books SET category=:name WHERE category_id=:id",
        name=body.name,
        id=cid,
    )
    return await save(db)


@router.get("/authors")
async def authors(db: DB, user: Staff, f: Page):
    """馆员 user 在 db 按 f 查询可同名的作者。"""
    return await paged(
        db,
        f,
        """SELECT a.id,a.name,a.note,COUNT(b.id) titles FROM authors a LEFT JOIN book_authors ba ON a.id=ba.author_id
        LEFT JOIN books b ON b.id=ba.book_id AND b.archived_at IS NULL GROUP BY a.id""",
        "id DESC",
        "name,note,id",
    )


@router.post("/authors")
async def add_author(body: Author, db: DB, user: Staff):
    """馆员 user 按 body 在 db 新增作者。"""
    result = await run(
        db, "INSERT INTO authors(name,note) VALUES (:name,:note)", **body.model_dump()
    )
    return await save(db, {"id": result.lastrowid})


@router.patch("/authors/{aid}")
async def update_author(aid: int, body: Author, db: DB, user: Staff):
    """馆员 user 在 db 按 body 修改 aid，依原署名顺序更新书目。"""
    await one(db, "SELECT id FROM authors WHERE id=:id FOR UPDATE", id=aid)
    await run(
        db,
        "UPDATE authors SET name=:name,note=:note WHERE id=:id",
        id=aid,
        **body.model_dump(),
    )
    bylines = await rows(
        db,
        """SELECT ba.book_id,GROUP_CONCAT(a.name ORDER BY ba.author_order SEPARATOR '、') byline
        FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id IN
        (SELECT book_id FROM book_authors WHERE author_id=:id) GROUP BY ba.book_id ORDER BY ba.book_id""",
        id=aid,
    )
    for line in bylines:
        if len(line["byline"]) > 60:
            raise HTTPException(409, "该修改会使书目署名超过 60 字")
        await run(db, "UPDATE books SET author=:byline WHERE id=:book_id", **line)
    return await save(db)


@router.get("/admin/users")
async def users(db: DB, user: Admin, f: Page):
    """系统管理员 user 在 db 使用 f 检索非敏感账号信息。"""
    return await paged(
        db,
        f,
        "SELECT id,name,username,role,status,card_no,created_at FROM users",
        "id",
        "name,username,card_no,role",
        "created_at",
    )


@router.patch("/admin/users/{uid}")
async def change_user(uid: int, body: Account, db: DB, user: Admin):
    """管理员 user 在 db 按 body 调整 uid，串行检查最后一名管理员并撤销会话。"""
    admins = await rows(
        db,
        "SELECT id FROM users WHERE role='admin' AND status='ACTIVE' ORDER BY id FOR UPDATE",
    )
    if user.id not in [a["id"] for a in admins]:
        raise HTTPException(403, "管理员身份已变更")
    if (
        len(admins) == 1
        and uid == user.id
        and (body.role != "admin" or body.status != "ACTIVE")
    ):
        raise HTTPException(409, "必须保留至少一个可用系统管理员")
    current = await one(
        db, "SELECT role,status FROM users WHERE id=:id FOR UPDATE", id=uid
    )
    if current["status"] == "CLOSED":
        raise HTTPException(409, "已注销账号不能重新启用")
    if body.status == "CLOSED":
        debt = await one(
            db,
            """SELECT EXISTS(SELECT 1 FROM loans WHERE user_id=:uid AND returned_at IS NULL)
            OR EXISTS(SELECT 1 FROM fines f JOIN loans l ON l.id=f.loan_id WHERE l.user_id=:uid AND f.paid_at IS NULL)
            OR EXISTS(SELECT 1 FROM reservations WHERE active_user_id=:uid) pending""",
            uid=uid,
        )
        if debt["pending"]:
            raise HTTPException(409, "请先处理在借、预约和待缴账单")
    if current != body.model_dump():
        await run(
            db,
            "UPDATE users SET role=:role,status=:status,closed_at=IF(:status='CLOSED',UTC_TIMESTAMP(6),NULL) WHERE id=:id",
            id=uid,
            **body.model_dump(),
        )
        await run(db, "DELETE FROM auth_sessions WHERE user_id=:id", id=uid)
    return await save(db)


@router.get("/admin/policies")
async def policies(db: DB, user: Admin, f: Page):
    """管理员 user 在 db 按 f 查询有版本的规则。"""
    return await paged(
        db,
        f,
        """SELECT p.*,CASE WHEN effective_at>UTC_TIMESTAMP(6) THEN 'FUTURE'
        WHEN id=(SELECT id FROM loan_policies WHERE effective_at<=UTC_TIMESTAMP(6) ORDER BY effective_at DESC LIMIT 1) THEN 'CURRENT'
        ELSE 'OLD' END status FROM loan_policies p""",
        "effective_at DESC",
    )


@router.post("/admin/policies")
async def publish(body: Policy, db: DB, user: Admin):
    """管理员 user 在 db 发布未来生效的 body，并记录本次规则版本。"""
    if body.effective_at.tzinfo is None or body.effective_at <= datetime.now(UTC):
        raise HTTPException(400, "请选择带时区的未来生效时间")
    values = body.model_dump()
    values["effective_at"] = body.effective_at.astimezone(UTC).replace(tzinfo=None)
    result = await run(
        db,
        """INSERT INTO loan_policies(effective_at,max_loans,loan_days,max_renewals,renew_days,hold_hours,fine_per_day,fine_cap)
        VALUES (:effective_at,:max_loans,:loan_days,:max_renewals,:renew_days,:hold_hours,:fine_per_day,:fine_cap)""",
        **values,
    )
    await run(
        db,
        """INSERT INTO operation_logs(actor_id,actor_kind,action,entity_type,entity_id,after_data,request_id,created_at)
        VALUES (:uid,'USER','POLICY_PUBLISHED','loan_policies',:id,:data,@request_id,UTC_TIMESTAMP(6))""",
        uid=user.id,
        id=result.lastrowid,
        data=body.model_dump_json(),
    )
    return await save(db, {"id": result.lastrowid})


@router.get("/admin/logs")
async def logs(db: DB, user: Admin, f: Page):
    """管理员 user 在 db 通过 f 追溯人员、对象、请求号和日期。"""
    return await paged(
        db,
        f,
        """SELECT l.*,COALESCE(u.name,'系统任务') actor,l.action status FROM operation_logs l
        LEFT JOIN users u ON l.actor_id=u.id""",
        "id DESC",
        "actor,actor_id,request_id,entity_type,entity_id,action",
        "created_at",
    )
