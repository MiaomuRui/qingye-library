"""图书查询、管理、收藏和受保护本地文件业务。"""

from datetime import datetime, UTC
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
from sqlalchemy import select, delete, func, or_, text, bindparam
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from database import BookDB, FavoriteDB, UserDB, AuthSessionDB
from dependencies import password_context, issue_token
from schemas import (
    BookCreate,
    BookOut,
    BookFile,
    RegisterRequest,
    PasswordChangeRequest,
)

RESOURCE_ROOT = (Path(__file__).parent / "resources" / "books").resolve()


def utcnow():
    """返回用于 MySQL DATETIME 的当前 UTC 时间；无参数。"""
    return datetime.now(UTC).replace(tzinfo=None)


def book_out(book: BookDB) -> BookOut:
    """将 book 转为公开资料，隐藏内部文件路径。"""
    result = BookOut.model_validate(book)
    if book.file_name is not None:
        result.file = BookFile(
            name=book.file_name,
            format=book.file_format,
            size=book.file_size,
            url=f"/books/{book.id}/download",
        )
    return result


async def catalog(db, books, uid):
    """为 db 中一页 books 批量附加库存、署名及 uid 的预约。"""
    records = {book.id: book_out(book) for book in books}
    if not records:
        return []
    query = text("""SELECT v.*,r.status,c.name category_name,
        (SELECT GROUP_CONCAT(author_id ORDER BY author_order) FROM book_authors WHERE book_id=v.book_id) ids,
        (SELECT GROUP_CONCAT(a.name ORDER BY ba.author_order SEPARATOR '、') FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id=v.book_id) byline
        FROM v_book_inventory v JOIN books b ON v.book_id=b.id LEFT JOIN categories c ON c.id=b.category_id
        LEFT JOIN reservations r ON r.book_id=v.book_id AND r.active_user_id=:uid
        WHERE v.book_id IN :ids""").bindparams(bindparam("ids", expanding=True))
    for row in (await db.execute(query, {"ids": list(records), "uid": uid})).mappings():
        item = records[row.book_id]
        for key in ("available_copies", "total_copies", "loaned_copies", "held_copies"):
            setattr(item, key, row[key])
        item.reservation_status = row.status
        item.category = row.category_name
        item.author = row.byline
        item.author_ids = [int(n) for n in row.ids.split(",")] if row.ids else []
    return list(records.values())


async def link_catalog(db, book, ids):
    """用 db 关联 book 的分类及有序作者 ids，无编号时按署名查找。"""
    await db.execute(
        text(
            "INSERT INTO categories(name) VALUES (:n) ON DUPLICATE KEY UPDATE name=categories.name"
        ),
        {"n": book.category},
    )
    book.category_id = await db.scalar(
        text("SELECT id FROM categories WHERE name=:n AND enabled=1"),
        {"n": book.category},
    )
    if not book.category_id:
        raise HTTPException(409, "该分类已停用")
    if ids is None:
        ids = []
        for name in (a.strip() for a in book.author.split("、")):
            if not name:
                raise HTTPException(400, "作者姓名不能为空")
            matches = (
                (
                    await db.execute(
                        text("SELECT id FROM authors WHERE name=:n"), {"n": name}
                    )
                )
                .scalars()
                .all()
            )
            if len(matches) > 1:
                raise HTTPException(409, f"存在同名作者 {name}，请指定作者编号")
            ids.append(
                matches[0]
                if matches
                else (
                    await db.execute(
                        text("INSERT INTO authors(name) VALUES (:n)"), {"n": name}
                    )
                ).lastrowid
            )
    names = [
        await db.scalar(text("SELECT name FROM authors WHERE id=:i"), {"i": i})
        for i in ids
    ]
    if len(ids) != len(set(ids)) or not all(names) or len("、".join(names)) > 60:
        raise HTTPException(400, "作者编号无效、重复或署名超过 60 字")
    book.author = "、".join(names)
    await db.flush()
    await db.execute(
        text("DELETE FROM book_authors WHERE book_id=:id"), {"id": book.id}
    )
    await db.execute(
        text(
            "INSERT INTO book_authors(book_id,author_id,author_order) VALUES (:b,:a,:n)"
        ),
        [{"b": book.id, "a": aid, "n": n} for n, aid in enumerate(ids, 1)],
    )


async def check_withdraw(db, bid, archive=False):
    """检查 db 的书目 bid 有无有效预约，archive 时还须检查在借记录。"""
    if await db.scalar(
        text(
            "SELECT 1 FROM reservations WHERE book_id=:id AND active_user_id IS NOT NULL LIMIT 1"
        ),
        {"id": bid},
    ):
        raise HTTPException(409, "书目仍有排队或留书，请先完成预约")
    if archive and await db.scalar(
        text("SELECT 1 FROM v_current_loans WHERE book_id=:id LIMIT 1"), {"id": bid}
    ):
        raise HTTPException(409, "书目仍有在借副本，请先归还")


class AuthService:
    @staticmethod
    async def register(db: AsyncSession, request: RegisterRequest) -> UserDB:
        """在 db 注册 request 指定的普通读者，唯一用户名冲突返回409。"""
        user = UserDB(
            username=request.username,
            name=request.username,
            role="reader",
            password_hash=password_context.hash(request.password),
        )
        db.add(user)
        try:
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            if error.orig.args and error.orig.args[0] == 1062:
                raise HTTPException(409, "用户名已存在") from error
            raise
        await db.refresh(user)
        return user

    @staticmethod
    async def login(
        db: AsyncSession,
        username: str,
        password: str,
        portal: Literal["reader", "admin"] = "reader",
    ):
        """锁定 db 中 username，验证 password 和 portal 权限后按数据库角色签发会话。"""
        user = await db.scalar(
            select(UserDB)
            .where(UserDB.username == username)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or not password_context.verify(password, user.password_hash):
            raise HTTPException(
                401, "用户名或密码错误", headers={"WWW-Authenticate": "Bearer"}
            )
        if user.status != "ACTIVE":
            raise HTTPException(403, "账号已冻结或注销，请联系管理员")
        if portal == "admin" and user.role not in ("admin", "librarian"):
            raise HTTPException(403, "此账户无管理员入口权限")
        token = await issue_token(db, user)
        return user, token

    @staticmethod
    async def change_password(
        db: AsyncSession, user_id: int, request: PasswordChangeRequest
    ):
        """锁定 db 中 user_id 的最新密码，验证 request 后改密并撤销全部会话。"""
        user = await db.scalar(
            select(UserDB)
            .where(UserDB.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise HTTPException(401, "登录已失效，请重新登录")
        if not password_context.verify(request.old_password, user.password_hash):
            raise HTTPException(400, "当前密码错误")
        user.password_hash = password_context.hash(request.new_password)
        await db.execute(delete(AuthSessionDB).where(AuthSessionDB.user_id == user_id))
        await db.commit()


class BookService:
    @staticmethod
    async def get_book_by_id(
        db: AsyncSession, book_id: int, include_hidden: bool = False
    ) -> BookDB:
        """按 book_id 查询 db；include_hidden 仅用于内部管理。"""
        book = await db.get(BookDB, book_id, with_for_update=include_hidden)
        if (
            book is None
            or book.archived_at
            or (not include_hidden and not book.published)
        ):
            raise HTTPException(404, "图书不存在")
        return book

    @staticmethod
    async def create_book(db: AsyncSession, book_in: BookCreate) -> BookDB:
        """将 book_in 图书资料写入 db。"""
        book = BookDB(
            **book_in.model_dump(exclude={"author_ids"}),
            created_at=utcnow(),
            published_at=utcnow() if book_in.published else None,
        )
        db.add(book)
        await link_catalog(db, book, book_in.author_ids)
        await db.commit()
        await db.refresh(book)
        return book

    @staticmethod
    async def update_book(
        db: AsyncSession, book_id: int, book_in: BookCreate
    ) -> BookDB:
        """用 book_in 更新 db 内 book_id，保留文件和创建时间。"""
        book = await BookService.get_book_by_id(db, book_id, True)
        if book_in.published and not book.published:
            book.published_at = utcnow()
        if not book_in.published:
            await check_withdraw(db, book_id)
        for key, value in book_in.model_dump(
            exclude={"author_ids"}, exclude_unset=True
        ).items():
            setattr(book, key, value)
        await link_catalog(db, book, book_in.author_ids)
        await db.commit()
        return book

    @staticmethod
    async def publish(db: AsyncSession, book_id: int, published: bool) -> BookDB:
        """将 db 的 book_id 上架状态设为 published。"""
        book = await BookService.get_book_by_id(db, book_id, True)
        if published and not book.published:
            book.published_at = utcnow()
        if not published:
            await check_withdraw(db, book_id)
        book.published = published
        await db.commit()
        return book

    @staticmethod
    async def list_book(
        db: AsyncSession,
        page: int,
        page_size: int,
        q: str = "",
        category: str | None = None,
        sort: str = "newest",
        include_hidden: bool = False,
    ):
        """按 db、分页、q 书名作者、category 和 sort 查询；include_hidden 包含下架。"""
        stmt = select(BookDB).where(BookDB.archived_at.is_(None))
        if not include_hidden:
            stmt = stmt.where(BookDB.published.is_(True))
        if q.strip():
            term = (
                "%"
                + q.strip()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
                + "%"
            )
            stmt = stmt.where(
                or_(
                    BookDB.name.like(term, escape="\\"),
                    BookDB.author.like(term, escape="\\"),
                    BookDB.isbn == q.strip().replace("-", "").replace(" ", ""),
                )
            )
        if category is not None:
            stmt = stmt.where(BookDB.category == category)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        order = {
            "newest": (BookDB.published_at.desc(), BookDB.id.desc()),
            "name": (BookDB.name.asc(), BookDB.id.asc()),
            "author": (BookDB.author.asc(), BookDB.id.asc()),
        }[sort]
        items = (
            await db.scalars(
                stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)
            )
        ).all()
        return items, total

    @staticmethod
    async def delete_book(db: AsyncSession, book_id: int):
        """归档 db 中 book_id，保留历史记录及收藏关系。"""
        book = await BookService.get_book_by_id(db, book_id, True)
        await check_withdraw(db, book_id, True)
        book.archived_at = utcnow()
        book.published = False
        await db.commit()

    @staticmethod
    async def favorites(db: AsyncSession, user_id: int):
        """查询 db 内 user_id 的所有已上架收藏。"""
        return (
            await db.scalars(
                select(BookDB)
                .join(FavoriteDB, FavoriteDB.book_id == BookDB.id)
                .where(
                    FavoriteDB.user_id == user_id,
                    BookDB.published.is_(True),
                    BookDB.archived_at.is_(None),
                )
                .order_by(BookDB.published_at.desc(), BookDB.id.desc())
            )
        ).all()

    @staticmethod
    async def set_favorite(db: AsyncSession, user_id: int, book_id: int, enabled: bool):
        """在 db 为 user_id 幂等设置 book_id 收藏 enabled。"""
        if enabled:
            await BookService.get_book_by_id(db, book_id)
            stmt = insert(FavoriteDB).values(user_id=user_id, book_id=book_id)
            await db.execute(
                stmt.on_duplicate_key_update(book_id=stmt.inserted.book_id)
            )
        else:
            await db.execute(
                delete(FavoriteDB).where(
                    FavoriteDB.user_id == user_id, FavoriteDB.book_id == book_id
                )
            )
        await db.commit()

    @staticmethod
    async def download(db: AsyncSession, book_id: int):
        """校验 db 中 book_id 已上架且文件在资源目录内并存在。"""
        book = await BookService.get_book_by_id(db, book_id)
        if not book.file_path or not book.file_name:
            raise HTTPException(404, "本书暂无下载文件")
        path = (RESOURCE_ROOT / book.file_path).resolve()
        if not path.is_relative_to(RESOURCE_ROOT) or not path.is_file():
            raise HTTPException(404, "下载文件不存在")
        return path, book.file_name

    @staticmethod
    async def categories(db: AsyncSession):
        """查询 db 的启用分类。"""
        return (
            await db.scalars(
                text("SELECT name FROM categories WHERE enabled=1 ORDER BY name")
            )
        ).all()

    @staticmethod
    async def overview(db: AsyncSession, user_id: int):
        """汇总 db 上架目录及 user_id 的可见收藏，附最新四本与推荐。"""
        visible = BookDB.published.is_(True) & BookDB.archived_at.is_(None)
        count = await db.scalar(select(func.count()).select_from(BookDB).where(visible))
        downloadable = await db.scalar(
            select(func.count())
            .select_from(BookDB)
            .where(visible, BookDB.file_path.is_not(None))
        )
        favorite_count = await db.scalar(
            select(func.count())
            .select_from(FavoriteDB)
            .join(BookDB, BookDB.id == FavoriteDB.book_id)
            .where(FavoriteDB.user_id == user_id, visible)
        )
        latest = (
            await db.scalars(
                select(BookDB)
                .where(visible)
                .order_by(BookDB.published_at.desc(), BookDB.id.desc())
                .limit(4)
            )
        ).all()
        recommendation = await db.scalar(
            select(BookDB).where(visible).order_by(BookDB.id).limit(1)
        )
        return {
            "book_count": count,
            "downloadable_count": downloadable,
            "favorite_count": favorite_count,
            "latest_books": await catalog(db, latest, user_id),
            "recommendation": (await catalog(db, [recommendation], user_id))[0]
            if recommendation
            else None,
            "active_count": await db.scalar(
                text(
                    "SELECT COUNT(*) FROM loans WHERE user_id=:uid AND returned_at IS NULL"
                ),
                {"uid": user_id},
            ),
            "unread": await db.scalar(
                text(
                    "SELECT COUNT(*) FROM notifications WHERE user_id=:uid AND read_at IS NULL"
                ),
                {"uid": user_id},
            ),
            "due_date": await db.scalar(
                text(
                    "SELECT MIN(due_date) FROM loans WHERE user_id=:uid AND returned_at IS NULL"
                ),
                {"uid": user_id},
            ),
        }
