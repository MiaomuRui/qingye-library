"""将预期 HTTP 与参数错误转换为统一响应，保留未知异常原始堆栈。"""

from fastapi import Request, FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from fastapi.exceptions import RequestValidationError
from schemas import ResponseModel
from sqlalchemy.exc import DBAPIError

REASONS = {
    "BOOK_UNAVAILABLE": "图书不存在、已下架或已归档",
    "READER_INACTIVE": "借阅证已停用",
    "REQUEST_CONFLICT": "请求号已用于其他借阅",
    "RESERVED_FOR_OTHER": "该副本已为其他读者留书",
    "COPY_UNAVAILABLE": "该副本当前不可借",
    "USE_HELD_COPY": "请领取已为你保留的副本",
    "LOAN_LIMIT": "已达到借阅上限",
    "OVERDUE": "有逾期未还图书，请先归还",
    "DUPLICATE_TITLE": "同一版本只能同时借一册",
    "LOAN_CLOSED": "借阅已结束或记录不匹配",
    "OTHER_WAITING": "该书已有其他读者预约，暂不能续借",
    "RENEW_LIMIT": "已达到续借次数上限",
    "RESERVATION_CLOSED": "预约已结束或无权操作",
    "IN_STOCK": "该书有可借副本，可到馆借阅",
    "NO_COPIES": "暂无可流通副本",
    "ALREADY_RESERVED": "你已预约该书",
    "DUPLICATE": "编号、名称、ISBN 或收据号已存在",
    "BUSY": "该记录正在办理，请稍后重试",
}


def register_exception_handler(app: FastAPI):
    """向 app 注册预期错误响应处理器。"""

    @app.exception_handler(DBAPIError)
    async def conflict(request: Request, exc: DBAPIError):
        """把 request 的已知 MySQL 业务异常 exc 转成可识别的冲突。"""
        code, *args = exc.orig.args
        reason = (
            args[0]
            if code == 1644 and args
            else {1062: "DUPLICATE", 1205: "BUSY", 1213: "BUSY"}.get(code)
        )
        if reason not in REASONS:
            raise exc
        return JSONResponse(
            status_code=409,
            content={"code": 409, "msg": REASONS[reason], "data": {"reason": reason}},
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        """为 request 的 HTTP 错误 exc 保留状态码与认证头。"""
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content=ResponseModel(
                code=exc.status_code, msg=str(exc.detail)
            ).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ):
        """将 request 的校验错误 exc 转为可读 400 响应。"""
        errors = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
            for err in exc.errors()
        )
        return JSONResponse(
            status_code=400,
            content=ResponseModel(code=400, msg=f"参数校验失败: {errors}").model_dump(),
        )
