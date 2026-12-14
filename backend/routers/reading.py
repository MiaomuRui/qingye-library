"""读者资料、文件版本、阅读会话、评价和消息。"""

from datetime import datetime, UTC
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, UploadFile, HTTPException
from pydantic import Field
from business import DB, Reader, Staff, Page, Input, run, one, ok, save, paged
from services import RESOURCE_ROOT, BookService

router = APIRouter(tags=["阅读与消息"])
MAX_FILE = 5 * 1024 * 1024


class Feedback(Input):
    rating: int = Field(ge=1, le=5, strict=True)
    body: str = Field("", max_length=1000)


class Progress(Input):
    position: int = Field(ge=0, le=MAX_FILE)
    updated_at: datetime


class Profile(Input):
    name: str = Field(min_length=1, max_length=60)


def normalize(content: bytes):
    """将 content 统一为 UTF-8 和 LF，拒绝空文件、二进制及超限内容。"""
    if len(content) > MAX_FILE:
        raise HTTPException(413, "TXT 文件上限为 5 MiB")
    try:
        body = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "请选择 UTF-8 编码的 TXT 文件") from exc
    if not body.strip() or any(ord(c) < 32 and c not in "\n\t" for c in body):
        raise HTTPException(400, "文件为空或含二进制控制字符")
    return body


@router.patch("/auth/me")
async def edit_profile(body: Profile, user: Reader, db: DB):
    """按 body 在 db 更新 user 的公开姓名。"""
    user.name = body.name
    return await save(db, {"name": user.name})


@router.put("/books/{bid}/file")
async def upload(bid: int, file: UploadFile, db: DB, user: Staff):
    """由 user 在 db 为 bid 上传 file，历史版本不会被覆盖。"""
    if not file.filename or Path(file.filename).suffix.lower() != ".txt":
        raise HTTPException(400, "仅支持 TXT 文件")
    content = normalize(await file.read(MAX_FILE + 1)).encode("utf-8")
    book = await BookService.get_book_by_id(db, bid, True)
    directory = RESOURCE_ROOT / "uploads"
    directory.mkdir(exist_ok=True)
    path = directory / (uuid4().hex + ".txt")
    book.file_name = book.name + ".txt"
    book.file_path = path.relative_to(RESOURCE_ROOT).as_posix()
    book.file_hash = sha256(content).hexdigest()
    book.file_size = len(content)
    book.file_format = "TXT"
    with path.open("xb") as handle:
        handle.write(content)
    try:
        return await save(db, {"size": len(content), "version": book.file_hash})
    except Exception:
        path.unlink()
        raise


@router.post("/books/{bid}/reading")
async def read(bid: int, user: Reader, db: DB):
    """在 db 为 user 创建 bid 的新会话，仅恢复相同文件版本的位置。"""
    book = await BookService.get_book_by_id(db, bid, True)
    path, _ = await BookService.download(db, bid)
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != book.file_hash:
        raise HTTPException(409, "附件与登记版本不符，请联系馆员")
    content = normalize(raw)
    prev = (
        (
            await run(
                db,
                """SELECT position,file_hash FROM reading_records WHERE book_id=:b AND user_id=:uid
        ORDER BY updated_at DESC,id DESC LIMIT 1""",
                b=bid,
                uid=user.id,
            )
        )
        .mappings()
        .first()
    )
    changed = bool(prev and prev.file_hash != book.file_hash)
    pos = prev.position if prev and not changed else 0
    rid = (
        await run(
            db,
            """INSERT INTO reading_records(user_id,book_id,file_hash,position,started_at,updated_at)
        VALUES (:uid,:b,:h,:pos,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))""",
            uid=user.id,
            b=bid,
            h=book.file_hash,
            pos=pos,
        )
    ).lastrowid
    session = await one(
        db,
        "SELECT id,file_hash,position,updated_at FROM reading_records WHERE id=:id",
        id=rid,
    )
    return await save(
        db, dict(session, name=book.name, content=content, changed=changed)
    )


@router.patch("/reading/{rid}")
async def progress(rid: int, body: Progress, user: Reader, db: DB):
    """校验 db 中 user 对 rid 的所有权、当前版本及 body 的时间戳和偏移。"""
    item = await one(
        db,
        "SELECT book_id,file_hash FROM reading_records WHERE id=:id AND user_id=:uid",
        id=rid,
        uid=user.id,
    )
    book = await BookService.get_book_by_id(db, item["book_id"], True)
    path, _ = await BookService.download(db, book.id)
    latest = await one(
        db,
        "SELECT id FROM reading_records WHERE user_id=:uid AND book_id=:b ORDER BY updated_at DESC,id DESC LIMIT 1 FOR UPDATE",
        uid=user.id,
        b=book.id,
    )
    if latest["id"] != rid or book.file_hash != item["file_hash"]:
        raise HTTPException(409, "已有新会话或新版本，请重新打开阅读器")
    if body.updated_at.tzinfo is None or body.position > len(
        normalize(path.read_bytes())
    ):
        raise HTTPException(400, "阅读位置或时间不正确")
    result = await run(
        db,
        """UPDATE reading_records SET position=:pos,updated_at=UTC_TIMESTAMP(6)
        WHERE id=:id AND user_id=:uid AND updated_at=:old""",
        id=rid,
        uid=user.id,
        pos=body.position,
        old=body.updated_at.astimezone(UTC).replace(tzinfo=None),
    )
    if result.rowcount != 1:
        raise HTTPException(409, "进度已更新，请重新打开阅读器")
    return await save(
        db,
        await one(
            db, "SELECT position,updated_at FROM reading_records WHERE id=:id", id=rid
        ),
    )


@router.get("/me/reading")
async def history(db: DB, user: Reader, f: Page):
    """从 db 按 f 返回 user 的阅读历史，标识附件版本。"""
    return await paged(
        db,
        f,
        """SELECT r.id,r.position,r.book_id,r.updated_at,b.name,IF(r.file_hash=b.file_hash,'CURRENT','OLD') status
        FROM reading_records r JOIN books b ON b.id=r.book_id WHERE r.user_id=:uid AND b.published=1 AND b.archived_at IS NULL""",
        "updated_at DESC,id DESC",
        "name",
        "updated_at",
        uid=user.id,
    )


@router.get("/books/{bid}/reviews")
async def reviews(bid: int, db: DB, user: Reader, f: Page):
    """为 user 在 db 获取 bid 的评价统计、本人评价和 f 分页内容。"""
    await BookService.get_book_by_id(db, bid)
    page = await paged(
        db,
        f,
        """SELECT r.id,u.name,r.body,r.rating,r.updated_at,IF(r.user_id=:uid,'MINE','OTHER') status
      FROM reviews r JOIN users u ON u.id=r.user_id WHERE r.book_id=:bid""",
        "updated_at DESC,id DESC",
        uid=user.id,
        bid=bid,
    )
    page.data.update(
        await one(
            db,
            """SELECT ROUND(AVG(rating),2) average,MAX(IF(user_id=:uid,rating,NULL)) my_rating,
        MAX(IF(user_id=:uid,body,NULL)) my_body FROM reviews WHERE book_id=:b""",
            uid=user.id,
            b=bid,
        )
    )
    return page


@router.put("/books/{bid}/reviews")
async def review(bid: int, body: Feedback, user: Reader, db: DB):
    """用 body 在 db 新增或编辑 user 对 bid 的唯一评价。"""
    await BookService.get_book_by_id(db, bid)
    await run(
        db,
        """INSERT INTO reviews(user_id,book_id,rating,body,created_at,updated_at)
      VALUES (:u,:b,:rating,:body,UTC_TIMESTAMP(6),UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE rating=:rating,body=:body,updated_at=UTC_TIMESTAMP(6)""",
        u=user.id,
        b=bid,
        **body.model_dump(),
    )
    return await save(db)


@router.get("/me/notifications")
async def inbox(db: DB, user: Reader, f: Page):
    """从 db 按 f 读取 user 的站内消息。"""
    return await paged(
        db,
        f,
        """SELECT id,body,created_at,kind,read_at,IF(read_at IS NULL,'UNREAD','READ') status
        FROM notifications WHERE user_id=:uid""",
        "id DESC",
        "body",
        "created_at",
        uid=user.id,
    )


@router.patch("/notifications/{nid}")
async def mark_read(nid: int, db: DB, user: Reader):
    """在 db 标记 user 的 nid，仅保存首次已读时间。"""
    await run(
        db,
        "UPDATE notifications SET read_at=COALESCE(read_at,UTC_TIMESTAMP(6)) WHERE id=:id AND user_id=:uid",
        id=nid,
        uid=user.id,
    )
    return await save(
        db,
        await one(
            db,
            "SELECT read_at FROM notifications WHERE id=:id AND user_id=:uid",
            id=nid,
            uid=user.id,
        ),
    )
