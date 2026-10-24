"""예제 WMS(물류) 서비스 — 입고 선적의 처리 우선순위. 인증: Basic (env WMS_BASIC = user:password)."""

from __future__ import annotations

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from common import IdemKey, basic_auth, db, health, once

app = FastAPI(
    title="예제 WMS — 물류",
    version="1.0.0",
    description="입고 선적(shipment)을 조회하고 처리 우선순위를 바꾼다. URGENT 는 긴급 출하·입고 처리 대상이 된다. "
                "데이터는 예제 업무 DB 의 wms 스키마다.",
)
auth = basic_auth("WMS_BASIC")


class PriorityIn(BaseModel):
    priority: Literal["URGENT", "HIGH", "NORMAL"] = Field(..., description="새 우선순위")
    reason: str | None = Field(None, description="변경 사유 (되돌리기 호출은 비울 수 있다)")
    requestedBy: str | None = Field(None, description="요청자")


@app.get("/health", operation_id="health", include_in_schema=False)
def _health():
    return health()


def _shipment(conn, shipment_no: str) -> dict:
    row = conn.execute("SELECT shipment_no, ref_po_no, vendor_code, ship_status, delay_days, eta, priority "
                       "FROM wms.shipment WHERE shipment_no = %s", (shipment_no,)).fetchone()
    if not row:
        raise HTTPException(404, f"선적 {shipment_no} 가 없습니다")
    return row


@app.get("/shipments/{shipment_no}", operation_id="getShipment", summary="선적 조회", dependencies=[Depends(auth)])
def get_shipment(shipment_no: str):
    with db() as conn:
        return _shipment(conn, shipment_no)


@app.post("/shipments/{shipment_no}/priority", operation_id="setShipmentPriority", summary="선적 우선순위 변경",
          description="선적의 처리 우선순위를 바꾸고 이전 값을 돌려준다(status 는 바뀐 뒤의 값). 되돌릴 때도 쓴다.",
          dependencies=[Depends(auth)])
def set_shipment_priority(shipment_no: str, body: PriorityIn, idem: str | None = IdemKey):
    def run():
        with db() as conn:
            sh = _shipment(conn, shipment_no)
            if sh["ship_status"] == "DELIVERED" and body.priority != "NORMAL":
                raise HTTPException(409, f"선적 {shipment_no} 는 이미 입고됐습니다")
            conn.execute("UPDATE wms.shipment SET priority = %s WHERE shipment_no = %s", (body.priority, shipment_no))
            conn.execute("INSERT INTO wms.priority_change (shipment_no, priority, previous, reason, requested_by) "
                         "VALUES (%s, %s, %s, %s, %s)", (shipment_no, body.priority, sh["priority"], body.reason or "", body.requestedBy))
            # status = 바뀐 뒤의 값 — kinetic-action 이 이 값을 그래프 인스턴스에 되써 준다(writeback)
            return {"shipmentNo": shipment_no, "priority": body.priority, "previous": sh["priority"], "status": body.priority}
    return once(idem, run)


@app.get("/shipments", operation_id="listShipments", summary="선적 목록", dependencies=[Depends(auth)])
def list_shipments(min_delay: int = 0):
    with db() as conn:
        return conn.execute("SELECT shipment_no, ref_po_no, vendor_code, ship_status, delay_days, eta, priority "
                            "FROM wms.shipment WHERE delay_days >= %s ORDER BY delay_days DESC", (min_delay,)).fetchall()
