from sqlalchemy.orm import Session
from models import Order, CancellationRequest
from datetime import datetime, timezone

def get_order_by_number(
        db:Session,
        order_number:str,
        customer_id:int
):
    return db.query(Order).filter(
        Order.order_number == order_number,
        Order.customer_id == customer_id
    ).first()


def get_latest_cancellation_request(
        db:Session,
        order_id:int
):
    return db.query(CancellationRequest).filter(
        CancellationRequest.order_id == order_id
    ).order_by(
        CancellationRequest.requested_at.desc()
    ).first()


def create_cancellation_request(
    db: Session,
    order_id: int,
    reason: str | None,
    eligibility_reason: str
):
    now = datetime.now(timezone.utc)

    request = CancellationRequest(
        order_id=order_id,
        reason=reason,
        status="confirmed",
        is_eligible=True,
        eligibility_reason=eligibility_reason,
        requested_at=now,
        customer_confirmed_at=now
    )

    try:
        db.add(request)
        db.commit()
        db.refresh(request)

        return request

    except Exception:
        db.rollback()
        raise