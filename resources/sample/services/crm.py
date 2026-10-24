"""예제 CRM(고객) 서비스 — 고객 안내 발송·철회. 인증: Bearer (env CRM_TOKEN)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from common import IdemKey, bearer_auth, db, health, once

app = FastAPI(
    title="예제 CRM — 고객",
    version="1.0.0",
    description="고객에게 안내(지연·품질 조치 등)를 보내고, 잘못 보낸 안내는 철회한다. "
                "데이터는 예제 업무 DB 의 crm 스키마다.",
)
auth = bearer_auth("CRM_TOKEN")


class NoticeIn(BaseModel):
    custNo: str = Field(..., description="고객 번호 (예: C-200)")
    subject: str = Field(..., description="안내 제목")
    message: str = Field(..., description="안내 본문")
    requestedBy: str | None = Field(None, description="요청자")


class WithdrawIn(BaseModel):
    reason: str | None = Field(None, description="철회 사유")


@app.get("/health", operation_id="health", include_in_schema=False)
def _health():
    return health()


@app.get("/customers/{cust_no}", operation_id="getCustomer", summary="고객 조회 (보낸 안내 포함)", dependencies=[Depends(auth)])
def get_customer(cust_no: str):
    with db() as conn:
        c = conn.execute("SELECT cust_no, name, country FROM crm.customer WHERE cust_no = %s", (cust_no,)).fetchone()
        if not c:
            raise HTTPException(404, f"고객 {cust_no} 가 없습니다")
        c["notices"] = conn.execute("SELECT id, subject, status, created_at FROM crm.notice WHERE cust_no = %s ORDER BY id",
                                    (cust_no,)).fetchall()
        return c


@app.post("/notices", operation_id="createNotice", summary="고객 안내 발송", dependencies=[Depends(auth)])
def create_notice(body: NoticeIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            if not conn.execute("SELECT 1 FROM crm.customer WHERE cust_no = %s", (body.custNo,)).fetchone():
                raise HTTPException(404, f"고객 {body.custNo} 가 없습니다")
            row = conn.execute("INSERT INTO crm.notice (cust_no, subject, body, requested_by) VALUES (%s, %s, %s, %s) "
                               "RETURNING id", (body.custNo, body.subject, body.message, body.requestedBy)).fetchone()
            return {"id": row["id"], "custNo": body.custNo, "status": "SENT"}
    return once(idem, run)


@app.post("/notices/{notice_id}/withdraw", operation_id="withdrawNotice", summary="고객 안내 철회", dependencies=[Depends(auth)])
def withdraw_notice(notice_id: int, body: WithdrawIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            row = conn.execute("UPDATE crm.notice SET status = 'WITHDRAWN', withdrawn_at = now(), withdraw_note = %s "
                               "WHERE id = %s AND status = 'SENT' RETURNING id, cust_no", (body.reason, notice_id)).fetchone()
            if not row:
                raise HTTPException(409, f"안내 {notice_id} 는 철회할 수 없습니다(없거나 이미 철회됨)")
            return {"id": row["id"], "custNo": row["cust_no"], "status": "WITHDRAWN"}
    return once(idem, run)


@app.get("/notices", operation_id="listNotices", summary="보낸 안내 목록", dependencies=[Depends(auth)])
def list_notices():
    with db() as conn:
        return conn.execute("SELECT id, cust_no, subject, status, created_at FROM crm.notice ORDER BY id").fetchall()
