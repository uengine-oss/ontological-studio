"""예제 ERP(구매) 서비스 — 발주 보류·해제, 협력사 납기 독촉. 인증: X-API-Key (env ERP_API_KEY)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from common import IdemKey, api_key_auth, db, health, once

app = FastAPI(
    title="예제 ERP — 구매",
    version="1.0.0",
    description="발주(purchase order)를 보류하거나 되살리고, 늦어진 발주의 협력사에 납기 독촉을 보낸다. "
                "데이터는 예제 업무 DB 의 erp 스키마다.",
)
auth = api_key_auth("ERP_API_KEY")


class HoldIn(BaseModel):
    reason: str = Field(..., description="보류 사유")
    requestedBy: str | None = Field(None, description="요청자")


class ReleaseIn(BaseModel):
    reason: str | None = Field(None, description="해제 사유")


class ExpediteIn(BaseModel):
    poId: str = Field(..., description="발주 번호 (예: PO-001)")
    reason: str = Field(..., description="독촉 사유")
    requestedBy: str | None = Field(None, description="요청자")


class WithdrawIn(BaseModel):
    reason: str | None = Field(None, description="철회 사유")


@app.get("/health", operation_id="health", include_in_schema=False)
def _health():
    return health()


def _po(conn, po_id: str) -> dict:
    row = conn.execute("SELECT po_id, supplier_id, order_date, amount_usd, status FROM erp.purchase_order WHERE po_id = %s",
                       (po_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"발주 {po_id} 가 없습니다")
    return row


@app.get("/purchase-orders/{po_id}", operation_id="getPurchaseOrder", summary="발주 조회", dependencies=[Depends(auth)])
def get_purchase_order(po_id: str):
    with db() as conn:
        po = _po(conn, po_id)
        po["holds"] = conn.execute("SELECT id, reason, prev_status, held_at, released_at FROM erp.po_hold "
                                   "WHERE po_id = %s ORDER BY id", (po_id,)).fetchall()
        return po


@app.post("/purchase-orders/{po_id}/hold", operation_id="holdPurchaseOrder", summary="발주 보류",
          description="발주 상태를 ON_HOLD 로 바꾸고 이전 상태를 기록한다. 이미 보류 중이면 409.",
          dependencies=[Depends(auth)])
def hold_purchase_order(po_id: str, body: HoldIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            po = _po(conn, po_id)
            if po["status"] == "ON_HOLD":
                raise HTTPException(409, f"발주 {po_id} 는 이미 보류 중입니다")
            hold = conn.execute("INSERT INTO erp.po_hold (po_id, reason, prev_status, requested_by) "
                                "VALUES (%s, %s, %s, %s) RETURNING id", (po_id, body.reason, po["status"], body.requestedBy)).fetchone()
            conn.execute("UPDATE erp.purchase_order SET status = 'ON_HOLD' WHERE po_id = %s", (po_id,))
            return {"id": hold["id"], "poId": po_id, "status": "ON_HOLD", "previousStatus": po["status"]}
    return once(idem, run)


@app.post("/purchase-orders/{po_id}/release", operation_id="releasePurchaseOrder", summary="발주 보류 해제",
          description="가장 최근 보류를 풀고 발주를 보류 전 상태로 되돌린다. 보류 중이 아니면 409.",
          dependencies=[Depends(auth)])
def release_purchase_order(po_id: str, body: ReleaseIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            _po(conn, po_id)
            hold = conn.execute("SELECT id, prev_status FROM erp.po_hold WHERE po_id = %s AND released_at IS NULL "
                                "ORDER BY id DESC LIMIT 1", (po_id,)).fetchone()
            if not hold:
                raise HTTPException(409, f"발주 {po_id} 는 보류 중이 아닙니다")
            conn.execute("UPDATE erp.po_hold SET released_at = now(), release_note = %s WHERE id = %s", (body.reason, hold["id"]))
            conn.execute("UPDATE erp.purchase_order SET status = %s WHERE po_id = %s", (hold["prev_status"], po_id))
            return {"poId": po_id, "status": hold["prev_status"], "holdId": hold["id"]}
    return once(idem, run)


@app.post("/expedite-requests", operation_id="createExpediteRequest", summary="협력사 납기 독촉",
          description="발주의 협력사에 납기 독촉을 보낸다. 발주가 없으면 404.", dependencies=[Depends(auth)])
def create_expedite_request(body: ExpediteIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            po = _po(conn, body.poId)
            row = conn.execute("INSERT INTO erp.expedite_request (po_id, supplier_id, reason, requested_by) "
                               "VALUES (%s, %s, %s, %s) RETURNING id",
                               (body.poId, po["supplier_id"], body.reason, body.requestedBy)).fetchone()
            return {"id": row["id"], "poId": body.poId, "supplierId": po["supplier_id"], "status": "SENT"}
    return once(idem, run)


@app.post("/expedite-requests/{request_id}/withdraw", operation_id="withdrawExpediteRequest", summary="납기 독촉 철회",
          dependencies=[Depends(auth)])
def withdraw_expedite_request(request_id: int, body: WithdrawIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            row = conn.execute("UPDATE erp.expedite_request SET status = 'WITHDRAWN', withdrawn_at = now(), withdraw_note = %s "
                               "WHERE id = %s AND status = 'SENT' RETURNING id, po_id", (body.reason, request_id)).fetchone()
            if not row:
                raise HTTPException(409, f"독촉 {request_id} 는 철회할 수 없습니다(없거나 이미 철회됨)")
            return {"id": row["id"], "poId": row["po_id"], "status": "WITHDRAWN"}
    return once(idem, run)


@app.get("/expedite-requests", operation_id="listExpediteRequests", summary="납기 독촉 목록", dependencies=[Depends(auth)])
def list_expedite_requests():
    with db() as conn:
        return conn.execute("SELECT id, po_id, supplier_id, reason, status, created_at FROM erp.expedite_request ORDER BY id").fetchall()
