"""真实课程库的跨角色流通、账务、阅读版本、报表和权限回归。"""

import json
from datetime import date, timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url
from config import settings, DEMO_DB
from demo import ACCOUNTS
from main import app
from services import RESOURCE_ROOT

pytestmark = pytest.mark.skipif(
    not settings.QINGYE_DEMO or make_url(settings.DATABASE_URL).database != DEMO_DB,
    reason="仅使用独立课程库",
)


@pytest.fixture(scope="module")
def course():
    """为测试创建独立的读者、书目、馆藏和登录会话，结束后按本次编号清理。"""
    engine = create_engine(
        make_url(settings.DATABASE_URL).set(drivername="mysql+pymysql"),
        isolation_level="READ COMMITTED",
    )
    passwords = json.loads(ACCOUNTS.read_text(encoding="utf-8"))
    prefix = "course-" + uuid4().hex[:10]
    people = []
    books = []
    files = []
    with TestClient(app) as client:

        def login(name, password):
            """通过 HTTP 验证 name 和 password 后取得当前请求头。"""
            resp = client.post(
                "/auth/token", data={"username": name, "password": password}
            )
            assert resp.status_code == 200
            return {"Authorization": "Bearer " + resp.json()["data"]["access_token"]}

        admin = login("admin", passwords["admin"])
        staff = login("desk1", passwords["desk1"])
        try:
            for index in range(3):
                name = prefix + str(index)
                password = uuid4().hex
                member = client.post(
                    "/auth/register", json={"username": name, "password": password}
                ).json()["data"]
                people.append(dict(member, headers=login(name, password)))
            for i in range(7):
                data = {
                    "name": f"{prefix}-{i}",
                    "author": "林溪",
                    "author_ids": [1],
                    "category": "文学",
                    "description": "流通回归用书",
                    "published": True,
                    "price": 12.50,
                }
                bid = client.post("/books", json=data, headers=staff).json()["data"][
                    "id"
                ]
                books.append(bid)
                resp = client.post(
                    "/copies",
                    json={
                        "book_id": bid,
                        "barcode": prefix + str(i),
                        "location": "课程测试区",
                    },
                    headers=staff,
                )
                assert resp.status_code == 200, resp.text
            yield client, admin, staff, people, books, prefix, engine, files
        finally:
            for token in [admin, staff]:
                client.post("/auth/logout", headers=token)
            with engine.begin() as db:
                sql = db.exec_driver_sql
                for member in people:
                    sql("DELETE FROM notifications WHERE user_id=%s", (member["id"],))
                for bid in books:
                    sql("DELETE FROM reading_records WHERE book_id=%s", (bid,))
                    sql("DELETE FROM reviews WHERE book_id=%s", (bid,))
                    sql("DELETE FROM reservations WHERE book_id=%s", (bid,))
                    sql(
                        "DELETE f FROM fines f JOIN loans l ON l.id=f.loan_id JOIN book_copies c ON l.copy_id=c.id WHERE c.book_id=%s",
                        (bid,),
                    )
                    sql(
                        "DELETE l FROM loans l JOIN book_copies c ON c.id=l.copy_id WHERE c.book_id=%s",
                        (bid,),
                    )
                    sql("DELETE FROM book_copies WHERE book_id=%s", (bid,))
                    sql(
                        "DELETE FROM books WHERE id=%s AND name LIKE %s",
                        (bid, prefix + "%"),
                    )
                for member in people:
                    sql(
                        "DELETE FROM users WHERE id=%s AND username=%s",
                        (member["id"], member["username"]),
                    )
            for path in files:
                if path.parent == RESOURCE_ROOT / "uploads":
                    path.unlink()
            engine.dispose()


def test_authorization_and_queries(course):
    """用 course 的三个身份核对只读模板、导出、管理边界及最后一名管理员。"""
    c, admin, staff, people, _, _, engine, _ = course
    reader = people[0]["headers"]
    for url in ["/admin/users", "/admin/logs", "/admin/policies", "/lab/objects"]:
        assert c.get(url, headers=reader).status_code == 403
        assert c.get(url, headers=staff).status_code == 403
    for url in ["/reports/export", "/manage/loans", "/copies", "/reports/dashboard"]:
        assert c.get(url, headers=reader).status_code == 403
        assert c.get(url, headers=staff).status_code == 200
    meta = c.get("/lab/objects", headers=admin).json()["data"]
    assert len(meta["objects"]) == 36 and len(meta["queries"]) == 30
    sample = c.post("/lab/queries/1/run", headers=admin, json={}).json()["data"]
    assert sample["params"]["isbn"] == "9787000000018"
    for n in range(1, 31):
        page = c.post(f"/lab/queries/{n}/run", headers=admin, json=meta["examples"])
        assert page.status_code == 200, page.text
        data = page.json()["data"]
        assert len(data["list"]) <= 50
        if n in (10, 20):
            assert data["list"] == []
    assert (
        c.post(
            "/lab/queries/1/run", headers=admin, json={"sql": "SELECT 1"}
        ).status_code
        == 400
    )
    assert c.post("/lab/queries/99/run", headers=admin, json={}).status_code == 404
    assert c.post("/lab/queries/1/run", headers=staff, json={}).status_code == 403
    report = c.get("/reports/dashboard", headers=admin).json()["data"]
    assert len(report["trend"]) == 30
    assert sum(row["n"] for row in report["categories"]) == report["titles"]
    with engine.connect() as db:
        active = (
            db.exec_driver_sql(
                "SELECT id FROM users WHERE role='admin' AND status='ACTIVE'"
            )
            .scalars()
            .all()
        )
    if active == [1]:
        assert (
            c.patch(
                "/admin/users/1",
                headers=admin,
                json={"status": "FROZEN", "role": "admin"},
            ).status_code
            == 409
        )


def test_borrow_queue_and_settlement(course):
    """使用 course 对最后一册验证续借、预约、违约费、留书、取消与付款。"""
    c, _, staff, (a, b, d), books, prefix, engine, _ = course
    book = books[0]
    payload = {
        "barcode": prefix + "0",
        "card_no": a["card_no"],
        "request_id": str(uuid4()),
    }

    def borrow():
        """用相同请求编号提交借阅。"""
        return c.post("/loans", headers=staff, json=payload)

    loan = borrow().json()["data"]
    assert borrow().json()["data"]["id"] == loan["id"]
    lid = loan["id"]
    assert c.post(f"/loans/{lid}/renew", headers=b["headers"]).status_code == 409
    renewed = c.post(f"/loans/{lid}/renew", headers=a["headers"]).json()["data"]
    assert date.fromisoformat(renewed["due_date"]) - date.fromisoformat(
        loan["due_date"]
    ) == timedelta(days=15)
    assert c.post(f"/loans/{lid}/renew", headers=a["headers"]).status_code == 409
    for ahead, person in enumerate((b, d)):
        result = c.post(
            "/reservations", headers=person["headers"], json={"book_id": book}
        ).json()["data"]
        assert result["ahead"] == ahead
        person["rid"] = result["id"]
    assert (
        c.delete(f"/reservations/{b['rid']}", headers=d["headers"]).status_code == 404
    )
    assert c.delete(f"/books/{book}", headers=staff).status_code == 409
    assert (
        c.patch(
            f"/books/{book}/publication", headers=staff, json={"published": False}
        ).status_code
        == 409
    )
    with engine.begin() as db:
        db.exec_driver_sql(
            "UPDATE loans SET borrowed_at=UTC_TIMESTAMP()-INTERVAL 48 DAY,due_date=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 3 DAY WHERE id=%s",
            (lid,),
        )
    denied = c.post(
        "/loans",
        headers=staff,
        json={**payload, "barcode": prefix + "1", "request_id": str(uuid4())},
    )
    assert denied.json()["data"]["reason"] == "OVERDUE"

    def back():
        """按原借阅号和馆藏码归还。"""
        return c.post(
            f"/loans/{lid}/return", headers=staff, json={"barcode": prefix + "0"}
        )

    result = back().json()["data"]
    assert result["status"] == "HELD" and float(result["amount"]) == 1.5
    assert back().status_code == 409
    bill = result["fine_id"]
    payment = {"amount": "1.50", "receipt_no": prefix}
    assert (
        c.post(f"/fines/{bill}/pay", headers=a["headers"], json=payment).status_code
        == 403
    )
    assert (
        c.post(
            f"/fines/{bill}/pay", headers=staff, json=dict(payment, amount=2)
        ).status_code
        == 409
    )
    assert c.post(f"/fines/{bill}/pay", headers=staff, json=payment).status_code == 200
    assert c.post(f"/fines/{bill}/pay", headers=staff, json=payment).status_code == 409
    notice = c.get("/me/notifications", headers=b["headers"]).json()["data"]["list"][0]
    assert (
        c.patch(f"/notifications/{notice['id']}", headers=d["headers"]).status_code
        == 404
    )
    seen = [
        c.patch(f"/notifications/{notice['id']}", headers=b["headers"]).json()["data"][
            "read_at"
        ]
        for _ in range(2)
    ]
    assert seen[0] == seen[1]
    assert (
        c.delete(f"/reservations/{b['rid']}", headers=b["headers"]).status_code == 200
    )
    payload.update(card_no=d["card_no"], request_id=str(uuid4()))
    lid = borrow().json()["data"]["id"]
    assert back().json()["data"]["status"] == "AVAILABLE"
    assert c.delete(f"/books/{book}", headers=staff).status_code == 200
    assert c.get(f"/books/{book}", headers=a["headers"]).status_code == 404
    assert c.get("/me/loans", headers=a["headers"]).json()["data"]["total"] == 1


def test_quota_and_freeze(course):
    """以 course 第三名读者验证第六册拒借、冻结撤销会话及归还。"""
    c, admin, staff, people, _, prefix, _, _ = course
    user = people[2]
    active = []
    for n in range(1, 7):
        barcode = prefix + str(n)
        r = c.post(
            "/loans",
            json={
                "barcode": barcode,
                "card_no": user["card_no"],
                "request_id": str(uuid4()),
            },
            headers=staff,
        )
        if n == 6:
            assert r.status_code == 409 and r.json()["data"]["reason"] == "LOAN_LIMIT"
        else:
            assert r.status_code == 200, r.text
            active.append((r.json()["data"]["id"], barcode))
    assert (
        c.patch(
            f"/admin/users/{user['id']}",
            headers=admin,
            json={"role": "reader", "status": "FROZEN"},
        ).status_code
        == 200
    )
    assert c.get("/auth/me", headers=user["headers"]).status_code == 401
    for lid, barcode in active:
        assert (
            c.post(
                f"/loans/{lid}/return", json={"barcode": barcode}, headers=staff
            ).status_code
            == 200
        )
    assert (
        c.post(
            "/loans",
            json={
                "barcode": prefix + "1",
                "card_no": user["card_no"],
                "request_id": str(uuid4()),
            },
            headers=staff,
        ).json()["data"]["reason"]
        == "READER_INACTIVE"
    )
    assert (
        c.patch(
            f"/admin/users/{user['id']}",
            headers=admin,
            json={"role": "reader", "status": "ACTIVE"},
        ).status_code
        == 200
    )
    assert c.get("/auth/me", headers=user["headers"]).status_code == 401


def test_reading_and_reviews(course):
    """以 course 的真实文件和两位读者测试换版、过期写入及评价隔离。"""
    c, _, staff, (a, b, _), books, _, engine, files = course
    bid = books[1]
    base = f"/books/{bid}"

    def upload(content):
        """上传自有正文 content 并登记测试附件以便清理。"""
        r = c.put(
            base + "/file",
            headers=staff,
            files={"file": ("sample.txt", content.encode("utf-8"))},
        )
        assert r.status_code == 200, r.text
        with engine.connect() as db:
            files.append(
                RESOURCE_ROOT
                / db.exec_driver_sql(
                    "SELECT file_path FROM books WHERE id=%s", (bid,)
                ).scalar_one()
            )

    assert (
        c.put(
            base + "/file", headers=staff, files={"file": ("sample.txt", b"\x00bad")}
        ).status_code
        == 400
    )
    upload("沿河\r\n\U00020000青叶书房")
    session = c.post(base + "/reading", headers=a["headers"]).json()["data"]
    assert session["content"] == "沿河\n\U00020000青叶书房"
    path = f"/reading/{session['id']}"
    body = {"position": 4, "updated_at": session["updated_at"]}
    assert c.patch(path, headers=b["headers"], json=body).status_code == 404
    assert c.patch(path, headers=a["headers"], json=body).status_code == 200
    assert c.patch(path, headers=a["headers"], json=body).status_code == 409
    assert (
        c.post(base + "/reading", headers=a["headers"]).json()["data"]["position"] == 4
    )
    upload("换版后的短篇")
    changed = c.post(base + "/reading", headers=a["headers"]).json()["data"]
    assert changed["changed"] and changed["position"] == 0
    for score in [4, 5]:
        assert (
            c.put(
                base + "/reviews",
                headers=a["headers"],
                json={"rating": score, "body": "新评价"},
            ).status_code
            == 200
        )
    rating = c.get(base + "/reviews", headers=b["headers"]).json()["data"]
    assert (
        rating["total"] == 1
        and float(rating["average"]) == 5
        and rating["my_rating"] is None
    )


@pytest.mark.parametrize(
    "days,amount", [(0, 0), (1, 0.5), (39, 19.5), (40, 20), (41, 20)]
)
def test_fee_boundaries(course, days, amount):
    """核实 course 中实算逾期 days 天与预期金额 amount 一致。"""
    engine = course[6]
    with engine.connect() as db:
        assert (
            db.exec_driver_sql(
                "SELECT fn_calculate_fine(fn_overdue_days('2026-12-01',DATE_ADD('2026-12-01',INTERVAL %s DAY)),0.5,20)",
                (days,),
            ).scalar_one()
            == amount
        )
