"""馆藏入库、柜台借还、续借、预约和罚款登记。"""

from decimal import Decimal
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, HTTPException
from pydantic import Field
from business import DB, Reader, Staff, Input, Page, one, rows, run, save, paged, ok
from services import BookService

router = APIRouter(tags=["馆藏与借还"])
Code = Field(min_length=1, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")


class Barcode(Input):
    barcode: str = Code


class Borrow(Barcode):
    card_no: str = Code
    request_id: UUID


class Reserve(Input):
    book_id: int = Field(gt=0)


class CopyIn(Barcode):
    book_id: int = Field(gt=0)
    location: str = Field(min_length=1, max_length=80)


class CopyChange(Input):
    status: Literal["AVAILABLE", "REPAIR", "LOST", "RETIRED"]
    location: str = Field(min_length=1, max_length=80)


class Payment(Input):
    amount: Decimal = Field(gt=0, decimal_places=2, max_digits=10)
    receipt_no: str = Field(min_length=1, max_length=48, pattern=r"^[a-zA-Z0-9_-]+$")


COPIES = """SELECT c.*,b.name,b.isbn,b.published,l.id loan_id,l.due_date,u.card_no,u.name reader
 FROM book_copies c JOIN books b ON b.id=c.book_id LEFT JOIN loans l ON l.active_copy_id=c.id
 LEFT JOIN users u ON u.id=l.user_id WHERE b.archived_at IS NULL"""
LOANS = """SELECT l.id,l.user_id,l.borrowed_at,l.due_date,l.renew_count,l.returned_at,l.renewed_at,l.request_id,
 u.name reader,u.card_no,c.barcode,c.book_id,b.name,IF(l.returned_at IS NOT NULL,'RETURNED',IF(l.due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR),'OVERDUE','LOANED')) status,
 IF(l.returned_at IS NULL,fn_calculate_fine(fn_overdue_days(l.due_date,DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)),p.fine_per_day,p.fine_cap),NULL) estimated,
 CASE WHEN l.returned_at IS NOT NULL THEN '已归还' WHEN l.renew_count>=p.max_renewals THEN '已达续借上限'
 WHEN EXISTS(SELECT 1 FROM loans other WHERE other.user_id=u.id AND other.returned_at IS NULL AND other.due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)) THEN '存在逾期'
 WHEN EXISTS(SELECT 1 FROM reservations r WHERE r.book_id=b.id AND r.user_id<>u.id AND (r.status='WAITING' OR (r.status='HELD' AND r.expires_at>UTC_TIMESTAMP(6)))) THEN '他人已预约' END renew_block
 FROM loans l JOIN users u ON u.id=l.user_id JOIN book_copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id JOIN loan_policies p ON p.id=l.policy_id"""
HOLDS = """SELECT r.id,r.book_id,r.user_id,r.status,r.requested_at,r.held_at,r.expires_at,r.closed_at,b.name,c.barcode,u.name reader,u.card_no,
 IF(r.status='WAITING',(SELECT COUNT(*) FROM reservations a WHERE a.book_id=r.book_id AND a.status='WAITING' AND (a.requested_at,a.id)<(r.requested_at,r.id)),NULL) ahead
 FROM reservations r JOIN books b ON b.id=r.book_id JOIN users u ON u.id=r.user_id LEFT JOIN book_copies c ON c.id=r.copy_id"""
FINES = """SELECT f.*,b.name,u.name reader,u.card_no,c.barcode,l.user_id,IF(f.paid_at IS NULL,'UNPAID','PAID') status
 FROM fines f JOIN loans l ON l.id=f.loan_id JOIN users u ON u.id=l.user_id JOIN book_copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id"""


@router.get("/desk/readers/{card_no}")
async def reader_card(card_no: str, db: DB, user: Staff):
    """经办人 user 在 db 按 card_no 核实资格与当前政策。"""
    return ok(
        await one(
            db,
            """SELECT r.*,p.max_loans,DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)+INTERVAL p.loan_days DAY due_date
        FROM v_reader_statistics r CROSS JOIN (SELECT * FROM loan_policies WHERE effective_at<=UTC_TIMESTAMP(6) ORDER BY effective_at DESC LIMIT 1) p
        WHERE card_no=:card""",
            card=card_no,
        )
    )


@router.get("/copies/by-barcode/{barcode}")
async def scan(barcode: str, db: DB, user: Staff):
    """经办人 user 在 db 查看 barcode 的当前借阅号。"""
    return ok(await one(db, COPIES + " AND c.barcode=:bar", bar=barcode))


@router.get("/copies")
async def copies(db: DB, user: Staff, f: Page):
    """经办人 user 按 f 查询 db 的馆藏。"""
    return await paged(
        db, f, COPIES, "id DESC", "barcode,name,isbn,location", "acquired_at"
    )


@router.get("/books/{bid}/copies")
async def locations(bid: int, db: DB, user: Reader):
    """为 user 返回 db 中 bid 的在馆位置，隐藏借阅者。"""
    await BookService.get_book_by_id(db, bid)
    return ok(
        await rows(
            db,
            "SELECT barcode,location,status FROM book_copies WHERE book_id=:b AND status<>'RETIRED' ORDER BY id",
            b=bid,
        )
    )


@router.post("/copies")
async def add_copy(body: CopyIn, db: DB, user: Staff):
    """由 user 根据 body 在 db 入库并优先满足排队读者。"""
    await BookService.get_book_by_id(db, body.book_id, True)
    cid = (
        await run(
            db,
            "INSERT INTO book_copies(book_id,barcode,location,acquired_at) VALUES (:book_id,:barcode,:location,UTC_TIMESTAMP(6))",
            **body.model_dump(),
        )
    ).lastrowid
    await run(db, "CALL sp_expire_reservations(:b)", b=body.book_id)
    return await save(db, await one(db, COPIES + " AND c.id=:id", id=cid))


@router.patch("/copies/{cid}")
async def change_copy(cid: int, body: CopyChange, db: DB, user: Staff):
    """由 user 在 db 对 cid 执行 body 中允许的非借还状态变化。"""
    bid = (await one(db, "SELECT book_id FROM book_copies WHERE id=:id", id=cid))[
        "book_id"
    ]
    await BookService.get_book_by_id(db, bid, True)
    old = await one(
        db, "SELECT status FROM book_copies WHERE id=:id FOR UPDATE", id=cid
    )
    if old["status"] in ("HELD", "LOANED", "RETIRED"):
        raise HTTPException(409, "借出、留书或已报废的副本不可手工变更")
    await run(
        db,
        "UPDATE book_copies SET location=:location,status=:status,retired_at=IF(:status='RETIRED',UTC_TIMESTAMP(6),NULL) WHERE id=:id",
        id=cid,
        **body.model_dump(),
    )
    await run(db, "CALL sp_expire_reservations(:b)", b=bid)
    return await save(db)


@router.post("/loans")
async def borrow(body: Borrow, db: DB, user: Staff):
    """经办人 user 在 db 通过 body 的证号与馆藏码办理幂等借出。"""
    ids = await one(
        db,
        "SELECT u.id uid,c.id cid FROM users u CROSS JOIN book_copies c WHERE u.card_no=:card AND c.barcode=:bar",
        card=body.card_no,
        bar=body.barcode,
    )
    req = str(body.request_id)
    await run(db, "SET @request_id=:req", req=req)
    await run(
        db, "CALL sp_borrow_book(:uid,:cid,:staff,:req)", staff=user.id, req=req, **ids
    )
    return await save(db, await one(db, LOANS + " WHERE l.request_id=:req", req=req))


@router.post("/loans/{lid}/return")
async def give_back(lid: int, body: Barcode, db: DB, user: Staff):
    """user 在 db 核验 lid 和 body 条码，结算后返回账单与去向。"""
    cid = (
        await one(db, "SELECT id FROM book_copies WHERE barcode=:bar", bar=body.barcode)
    )["id"]
    await run(
        db, "CALL sp_return_book(:lid,:cid,:staff)", lid=lid, cid=cid, staff=user.id
    )
    return await save(
        db,
        await one(
            db,
            """SELECT l.id,c.status,c.barcode,b.name,f.id fine_id,COALESCE(f.amount,0) amount,r.expires_at FROM loans l
        JOIN book_copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id LEFT JOIN fines f ON f.loan_id=l.id
        LEFT JOIN reservations r ON r.held_copy_id=c.id WHERE l.id=:id""",
            id=lid,
        ),
    )


@router.post("/loans/{lid}/renew")
async def renew(lid: int, db: DB, user: Reader):
    """在 db 中仅续借 user 本人的 lid。"""
    await run(db, "CALL sp_renew_book(:lid,:uid)", lid=lid, uid=user.id)
    return await save(
        db,
        await one(
            db, LOANS + " WHERE l.id=:id AND l.user_id=:uid", id=lid, uid=user.id
        ),
    )


@router.post("/reservations")
async def reserve(body: Reserve, db: DB, user: Reader):
    """让 user 在 db 按 body 书目加入队列。"""
    await run(db, "CALL sp_reserve_book(:uid,:b,NULL)", uid=user.id, b=body.book_id)
    return await save(
        db,
        await one(
            db,
            HOLDS + " WHERE r.active_user_id=:uid AND r.book_id=:b",
            uid=user.id,
            b=body.book_id,
        ),
    )


@router.delete("/reservations/{rid}")
async def cancel(rid: int, db: DB, user: Reader):
    """在 db 取消 user 的 rid，立即分配给队首。"""
    row = await one(
        db,
        "SELECT book_id FROM reservations WHERE id=:id AND user_id=:uid",
        id=rid,
        uid=user.id,
    )
    await run(
        db, "CALL sp_reserve_book(:uid,:b,:rid)", uid=user.id, b=row["book_id"], rid=rid
    )
    return await save(db)


@router.post("/fines/{fid}/pay")
async def pay(fid: int, body: Payment, db: DB, user: Staff):
    """经办人 user 在 db 按 body 全额登记 fid 的唯一收据。"""
    result = await run(
        db,
        """UPDATE fines SET paid_at=UTC_TIMESTAMP(6),paid_by=:staff,receipt_no=:receipt_no
        WHERE id=:id AND amount=:amount AND paid_at IS NULL""",
        staff=user.id,
        id=fid,
        **body.model_dump(),
    )
    if result.rowcount != 1:
        raise HTTPException(409, "账单已缴、金额不符或账单不存在")
    return await save(db, await one(db, FINES + " WHERE f.id=:id", id=fid))


@router.get("/me/loans")
async def personal_loans(db: DB, user: Reader, f: Page):
    """从 db 按 f 读取 user 本人的借阅。"""
    return await paged(
        db,
        f,
        LOANS + " WHERE l.user_id=:uid",
        "returned_at IS NULL DESC,borrowed_at DESC,id DESC",
        "name,barcode",
        "borrowed_at",
        uid=user.id,
    )


@router.get("/me/reservations")
async def personal_reservations(db: DB, user: Reader, f: Page):
    """从 db 按 f 读取 user 本人的预约排位。"""
    return await paged(
        db,
        f,
        HOLDS + " WHERE r.user_id=:uid",
        "status IN ('WAITING','HELD') DESC,id DESC",
        "name,barcode",
        "requested_at",
        uid=user.id,
    )


@router.get("/me/fines")
async def personal_fines(db: DB, user: Reader, f: Page):
    """从 db 按 f 读取 user 本人的账单。"""
    return await paged(
        db,
        f,
        FINES + " WHERE l.user_id=:uid",
        "paid_at IS NULL DESC,id DESC",
        "name,receipt_no",
        "assessed_at",
        uid=user.id,
    )


@router.get("/manage/loans")
async def all_loans(db: DB, user: Staff, f: Page):
    """经办人 user 在 db 按 f 检索借阅流水。"""
    return await paged(
        db,
        f,
        LOANS,
        "borrowed_at DESC,id DESC",
        "name,barcode,card_no,reader",
        "borrowed_at",
    )


@router.get("/manage/reservations")
async def all_reservations(db: DB, user: Staff, f: Page):
    """经办人 user 在 db 按 f 检索预约。"""
    return await paged(
        db,
        f,
        HOLDS,
        "status IN ('WAITING','HELD') DESC,requested_at DESC,id DESC",
        "name,card_no,barcode,reader",
        "requested_at",
    )


@router.get("/manage/fines")
async def all_fines(db: DB, user: Staff, f: Page):
    """经办人 user 在 db 按 f 检索罚款。"""
    return await paged(
        db,
        f,
        FINES,
        "paid_at IS NULL DESC,assessed_at DESC,id DESC",
        "name,barcode,card_no,reader,receipt_no",
        "assessed_at",
    )
