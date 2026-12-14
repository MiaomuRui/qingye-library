"""仪表盘、受限 CSV 导出和课程实验的只读入口。"""

import csv
import io
import json
import re
from datetime import datetime, UTC
from pathlib import Path
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field
from sqlalchemy import text
from business import DB, Staff, Admin, Input, ok, one, rows, run, record
from experiments import RESULTS
from config import settings
from database import LabSession
from course_access import OBJECTS

router = APIRouter(tags=["统计和实验"])
QUERIES = {}
templates = (Path(__file__).resolve().parents[1] / "lab_queries.sql").read_text(
    encoding="utf-8"
)
for number, title, statement in re.findall(
    r"^-- (\d{2})  ([^\n]+)\n(.*?);", templates, re.S | re.M
):
    if not statement.lstrip().startswith(("SELECT", "WITH")):
        raise ValueError("课程模板只接受读查询")
    QUERIES[int(number)] = {
        "id": int(number),
        "title": title.rstrip("。"),
        "sql": statement,
        "params": sorted(text(statement).compile().params),
    }
if set(QUERIES) != set(range(1, 31)):
    raise ValueError("实验查询模板缺失")


class Parameters(Input):
    isbn: str = Field("9787000000018", pattern=r"^[0-9]{13}$")
    barcode: str = Field("BK0001", min_length=1, max_length=32)
    user_id: int = Field(4, gt=0)
    book_id: int = Field(4, gt=0)
    author_id: int = Field(7, gt=0)
    reservation_id: int = Field(498, gt=0)
    request_id: UUID = UUID("00000000-0000-4000-8000-000000000001")


@router.get("/reports/dashboard")
async def dashboard(db: DB, user: Staff):
    """在 db 为馆员 user 计算独立汇总指标，按上海自然日补全最近 30 天。"""
    data = await one(
        db,
        """SELECT COUNT(*) titles,COALESCE(SUM(total_copies),0) copies,COALESCE(SUM(available_copies),0) available,
      COALESCE(SUM(loaned_copies),0) loaned,COALESCE(SUM(held_copies),0) held,
      ROUND(100*SUM(loaned_copies)/NULLIF(SUM(loaned_copies+available_copies+held_copies),0),2) utilization,
      (SELECT COUNT(*) FROM v_overdue_loans) overdue,(SELECT COUNT(*) FROM reservations WHERE status='WAITING') waiting,
      (SELECT COUNT(*) FROM users WHERE role='reader') readers,(SELECT COUNT(*) FROM users WHERE role='reader' AND created_at IS NULL) unknown_date,
      (SELECT COUNT(*) FROM loans WHERE borrowed_at>=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 8 HOUR) today_issues,
      (SELECT COUNT(*) FROM loans WHERE returned_at>=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 8 HOUR) today_returns,
      (SELECT COALESCE(SUM(amount),0) FROM fines WHERE paid_at IS NULL) outstanding FROM v_book_inventory""",
    )
    data["trend"] = await rows(
        db,
        """WITH RECURSIVE dates AS (SELECT DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 29 DAY d
        UNION ALL SELECT d+INTERVAL 1 DAY FROM dates WHERE d<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR))
        SELECT d,COALESCE(SUM(issue_count),0) issues FROM dates LEFT JOIN v_popular_books ON d=issue_date GROUP BY d ORDER BY d""",
    )
    data["popular"] = await rows(
        db,
        """SELECT b.id,b.name,SUM(issue_count) n FROM v_popular_books p JOIN books b ON b.id=p.book_id
        WHERE issue_date BETWEEN DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 29 DAY AND DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)
        GROUP BY b.id,b.name ORDER BY n DESC,b.id LIMIT 10""",
    )
    data["active"] = await rows(
        db,
        """SELECT u.id,u.name,COUNT(*) n FROM loans l JOIN users u ON u.id=l.user_id WHERE u.role='reader'
        AND l.borrowed_at>=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 29 DAY-INTERVAL 8 HOUR GROUP BY u.id,u.name ORDER BY n DESC,u.id LIMIT 10""",
    )
    data["categories"] = await rows(
        db,
        """SELECT COALESCE(g.name,'未分类') name,COUNT(*) n FROM books b
        LEFT JOIN categories g ON g.id=b.category_id WHERE b.archived_at IS NULL
        GROUP BY g.id,g.name ORDER BY n DESC,g.name""",
    )
    data["months"] = await rows(
        db, "SELECT * FROM v_monthly_statistics ORDER BY month_key DESC LIMIT 24"
    )
    return ok(data)


@router.get("/reports/export")
async def export(db: DB, user: Staff, kind: Literal["loans", "overdue"] = "loans"):
    """馆员 user 从 db 按 kind 导出借阅或逾期，转义电子表格公式。"""
    query = """SELECT l.id,u.card_no,b.name,c.barcode,l.borrowed_at+INTERVAL 8 HOUR,l.due_date,l.returned_at+INTERVAL 8 HOUR
       FROM loans l JOIN users u ON u.id=l.user_id JOIN book_copies c ON c.id=l.copy_id JOIN books b ON b.id=c.book_id"""
    if kind == "overdue":
        query += " WHERE l.returned_at IS NULL AND l.due_date<DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)"
    result = await run(db, query + " ORDER BY l.id DESC LIMIT 50001")
    records = result.all()
    if len(records) > 50000:
        raise HTTPException(409, "单次导出最多五万条记录")
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(
        ["借阅号", "借阅证号", "书名", "馆藏码", "借出时间", "应还日", "归还时间"]
    )
    for row in records:
        writer.writerow(
            [
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
                for v in row
            ]
        )
    return Response(
        out.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={kind}.csv",
            "Cache-Control": "no-store",
        },
    )


@router.get("/lab/objects")
async def objects(db: DB, user: Admin):
    """管理员 user 从 db 的数据字典读取对象和外键清单。"""
    names = await rows(
        db,
        """SELECT TABLE_TYPE kind,TABLE_NAME name FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name<>'alembic_version'
        UNION ALL SELECT routine_type,routine_name FROM information_schema.routines WHERE routine_schema=DATABASE()
        UNION ALL SELECT 'TRIGGER',trigger_name FROM information_schema.triggers WHERE trigger_schema=DATABASE()
        UNION ALL SELECT 'EVENT',event_name FROM information_schema.events WHERE event_schema=DATABASE() ORDER BY kind,name""",
    )
    links = await rows(
        db,
        """SELECT TABLE_NAME child,COLUMN_NAME field_name,REFERENCED_TABLE_NAME parent FROM information_schema.key_column_usage
        WHERE table_schema=DATABASE() AND referenced_table_name IS NOT NULL ORDER BY TABLE_NAME,COLUMN_NAME""",
    )
    examples = Parameters().model_dump(mode="json")
    if settings.QINGYE_DEMO:
        examples.update(
            await one(
                db,
                """SELECT (SELECT isbn FROM books WHERE id=1) isbn,(SELECT request_id FROM operation_logs ORDER BY id DESC LIMIT 1) request_id""",
            )
        )
    captured_at = None
    if settings.QINGYE_DEMO and settings.QINGYE_LAB_URL:
        snapshot = json.loads(OBJECTS.read_text(encoding="utf-8"))
        captured_at = snapshot["captured_at"]
        names = [
            obj for obj in names if obj["kind"] not in ("TRIGGER", "EVENT")
        ] + snapshot["objects"]
    return ok(
        {
            "objects": names,
            "links": links,
            "queries": list(QUERIES.values()),
            "examples": examples,
            "demo": settings.QINGYE_DEMO,
            "metadata_at": captured_at,
        }
    )


@router.get("/lab/experiments/{number}")
async def experiment(number: int, user: Admin):
    """管理员 user 按 number 查看演示库最近采集的独立实验输出。"""
    if not settings.QINGYE_DEMO or not RESULTS.is_file() or number not in range(1, 6):
        raise HTTPException(404, "暂无此实验记录")
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    return ok(
        {"captured_at": data["captured_at"], "result": data["results"][number - 1]}
    )


@router.post("/lab/queries/{number}/run")
async def query(number: int, body: Parameters, db: DB, user: Admin):
    """管理员 user 在 db 按 number 运行固定模板，body 只绑定标量参数。"""
    if number not in QUERIES:
        raise HTTPException(404, "查询编号不存在")
    template = QUERIES[number]
    params = body.model_dump(mode="json", include=set(template["params"]))
    async with LabSession() as lab:
        await run(lab, "START TRANSACTION READ ONLY")
        result = await run(
            lab,
            "SELECT * FROM (" + template["sql"] + ") AS approved_query LIMIT 51",
            **params,
        )
        data = [record(r) for r in result.mappings()]
    return ok(
        {
            "columns": list(result.keys()),
            "list": data[:50],
            "truncated": len(data) > 50,
            "captured_at": datetime.now(UTC),
            "params": params,
        }
    )
