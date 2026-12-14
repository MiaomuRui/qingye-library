"""在独立课程库用真实事务执行五项实验，将可复核的结果保存到本机。"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, UTC
from pathlib import Path
from statistics import median
from threading import Event
from time import perf_counter_ns
from uuid import uuid4
from sqlalchemy import make_url, create_engine
from sqlalchemy.exc import DBAPIError
from config import settings, DEMO_DB

RESULTS = Path(__file__).parent / ".local" / "experiments.json"


def check(condition, message):
    """当 condition 不成立时立即报告 message。"""
    if not condition:
        raise AssertionError(message)


def reject(conn, statement, args, reason):
    """验证 conn 执行 statement 和 args 时抛出的业务错误是 reason。"""
    try:
        conn.exec_driver_sql(statement, args)
    except DBAPIError as exc:
        check(exc.orig.args == (1644, reason), str(exc.orig))
        return reason
    raise AssertionError("操作应被拒绝 " + reason)


def explain(conn):
    """在 conn 的同一快照比较普通索引，预热后分别取五次耗时。"""
    uid = conn.exec_driver_sql(
        "SELECT user_id FROM loans GROUP BY user_id ORDER BY COUNT(*) DESC,user_id LIMIT 1"
    ).scalar_one()
    runs = {}
    expected = None
    for title, hint in [
        ("忽略历史索引", "IGNORE INDEX (ix_history)"),
        ("使用历史索引", "FORCE INDEX (ix_history)"),
    ]:
        query = f"SELECT id,copy_id,borrowed_at FROM loans {hint} WHERE user_id=%s ORDER BY borrowed_at DESC,id DESC LIMIT 20"
        result = conn.exec_driver_sql(query, (uid,)).all()
        check(result and (expected is None or result == expected), "索引结果不一致")
        expected = result
        times = []
        for _ in range(5):
            start = perf_counter_ns()
            conn.exec_driver_sql(query, (uid,)).all()
            times.append(round((perf_counter_ns() - start) / 1e6, 4))
        plan = conn.exec_driver_sql("EXPLAIN ANALYZE " + query, (uid,)).scalar_one()
        runs[title] = {
            "SQL": query.replace("%s", str(uid)),
            "返回行数": len(result),
            "耗时毫秒": times,
            "中位数毫秒": median(times),
            "执行计划": plan,
        }
    return runs


def perform(engine, bid, cid):
    """用 engine 的独立连接竞争实验书目 bid 的唯一副本 cid。"""
    results = []
    req = str(uuid4())
    began = Event()

    def contender():
        """第二个经办人提交竞争请求，失败后自动回滚。"""
        with engine.connect() as other:
            oid = other.exec_driver_sql("SELECT CONNECTION_ID()").scalar_one()
            began.set()
            reason = reject(
                other,
                "CALL sp_borrow_book(%s,%s,3,%s)",
                (6, cid, str(uuid4())),
                "COPY_UNAVAILABLE",
            )
            return oid, reason

    with engine.connect() as conn, ThreadPoolExecutor(max_workers=1) as pool:
        sql = conn.exec_driver_sql
        first = sql("SELECT CONNECTION_ID()").scalar_one()
        sql("SET @actor_id=2,@request_id=%s", (req,))
        sql("CALL sp_borrow_book(5,%s,2,%s)", (cid, req))
        future = pool.submit(contender)
        check(began.wait(5), "未连接到第二个数据库会话")
        check(not Event().wait(0.15) and not future.done(), "竞争事务未等待锁")
        conn.commit()
        second, reason = future.result(timeout=10)
        sql("CALL sp_borrow_book(5,%s,2,%s)", (cid, req))
        lid = sql("SELECT id FROM loans WHERE active_copy_id=%s", (cid,)).scalar_one()
        active = sql(
            "SELECT COUNT(*) FROM loans WHERE copy_id=%s AND returned_at IS NULL",
            (cid,),
        ).scalar_one()
        check(first != second and active == 1, "并发借阅冲突")
        results.append(
            {
                "连接一": first,
                "连接二": second,
                "请求号": req,
                "首笔借阅号": lid,
                "第二笔": reason,
                "重试后在借数": active,
            }
        )
        sql("CALL sp_reserve_book(6,%s,NULL)", (bid,))
        sql("CALL sp_reserve_book(4,%s,NULL)", (bid,))
        reject(conn, "CALL sp_renew_book(%s,5)", (lid,), "OTHER_WAITING")
        sql(
            "UPDATE loans SET borrowed_at=UTC_TIMESTAMP()-INTERVAL 71 DAY,due_date=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 41 DAY WHERE id=%s",
            (lid,),
        )
        sql("CALL sp_return_book(%s,%s,2)", (lid, cid))
        duplicate = reject(
            conn, "CALL sp_return_book(%s,%s,2)", (lid, cid), "LOAN_CLOSED"
        )
        amount = sql("SELECT amount FROM fines WHERE loan_id=%s", (lid,)).scalar_one()
        pay = "UPDATE fines SET paid_by=2,paid_at=UTC_TIMESTAMP(6),receipt_no=%s WHERE loan_id=%s AND paid_at IS NULL"
        counts = [sql(pay, (str(uuid4()), lid)).rowcount for _ in range(2)]
        check(counts == [1, 0] and amount == 20, "重复收款或金额不符")
        results.append(
            {
                "归还借阅号": lid,
                "重复归还": duplicate,
                "实收金额": str(amount),
                "先后两次缴费影响行数": counts,
            }
        )
        held = sql(
            "SELECT user_id FROM reservations WHERE held_copy_id=%s", (cid,)
        ).scalar_one()
        refusal = reject(
            conn,
            "CALL sp_borrow_book(4,%s,2,%s)",
            (cid, str(uuid4())),
            "RESERVED_FOR_OTHER",
        )
        sql(
            "UPDATE reservations SET held_at=UTC_TIMESTAMP()-INTERVAL 48 HOUR,expires_at=UTC_TIMESTAMP() WHERE held_copy_id=%s",
            (cid,),
        )
        for _ in range(2):
            sql("CALL sp_expire_reservations(%s)", (bid,))
        next_user = sql(
            "SELECT user_id FROM reservations WHERE held_copy_id=%s", (cid,)
        ).scalar_one()
        notices = sql(
            "SELECT COUNT(*) FROM notifications n JOIN reservations r ON n.dedupe_key=CONCAT('hold-',r.id) WHERE r.book_id=%s",
            (bid,),
        ).scalar_one()
        check((held, next_user, notices) == (6, 4, 2), "留书顺序异常")
        fifo = {
            "首次留书读者": held,
            "提前领取": refusal,
            "过期后读者": next_user,
            "两次调度后通知总数": notices,
        }
        rid = sql(
            "SELECT id FROM reservations WHERE held_copy_id=%s", (cid,)
        ).scalar_one()
        sql("CALL sp_reserve_book(4,%s,%s)", (bid, rid))
        conn.commit()
        request = str(uuid4())
        sql("SET @request_id=%s", (request,))
        sql("CALL sp_borrow_book(5,%s,2,%s)", (cid, request))
        verify = "SELECT status,(SELECT COUNT(*) FROM loans WHERE request_id=%s),(SELECT COUNT(*) FROM operation_logs WHERE request_id=%s) FROM book_copies WHERE id=%s"
        before = tuple(sql(verify, (request, request, cid)).one())
        conn.rollback()
        with engine.connect() as audit:
            after = tuple(audit.exec_driver_sql(verify, (request, request, cid)).one())
        check(
            before == ("LOANED", 1, 1) and after == ("AVAILABLE", 0, 0),
            "借阅未完整回滚",
        )
        results.extend(
            [
                {
                    "请求号": request,
                    "列": ["馆藏状态", "借阅数", "日志数"],
                    "事务内": before,
                    "回滚后独立查询": after,
                },
                fifo,
            ]
        )
        sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        results.append(explain(conn))
    return results


def run_experiments():
    """只在固定演示库生成实验副本，完成后清理本次实验行。"""
    url = make_url(settings.DATABASE_URL).set(drivername="mysql+pymysql")
    check(settings.QINGYE_DEMO and url.database == DEMO_DB, "实验仅允许在演示库运行")
    engine = create_engine(url, isolation_level="READ COMMITTED")
    with engine.begin() as db:
        sql = db.exec_driver_sql
        bid = sql(
            "INSERT INTO books(name,price,cover,created_at,published) VALUES ('并发实验专用书',0,'',UTC_TIMESTAMP(),1)"
        ).lastrowid
        cid = sql(
            "INSERT INTO book_copies(book_id,barcode,location,acquired_at) VALUES (%s,%s,'实验区',UTC_TIMESTAMP())",
            (bid, uuid4().hex),
        ).lastrowid
    try:
        results = perform(engine, bid, cid)
        data = {"captured_at": datetime.now(UTC).isoformat(), "results": results}
        RESULTS.parent.mkdir(exist_ok=True)
        RESULTS.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return data
    finally:
        with engine.begin() as db:
            sql = db.exec_driver_sql
            sql(
                "DELETE n FROM notifications n JOIN reservations r ON n.dedupe_key=CONCAT('hold-',r.id) WHERE r.book_id=%s",
                (bid,),
            )
            sql(
                "DELETE n FROM notifications n JOIN loans l ON n.dedupe_key=CONCAT('fine-',l.id) WHERE l.copy_id=%s",
                (cid,),
            )
            sql("DELETE FROM reservations WHERE book_id=%s", (bid,))
            sql(
                "DELETE f FROM fines f JOIN loans l ON l.id=f.loan_id WHERE l.copy_id=%s",
                (cid,),
            )
            sql("DELETE FROM loans WHERE copy_id=%s", (cid,))
            sql("DELETE FROM book_copies WHERE id=%s", (cid,))
            sql("DELETE FROM books WHERE id=%s", (bid,))
        engine.dispose()


if __name__ == "__main__":
    print(json.dumps(run_experiments(), ensure_ascii=False, indent=2))
