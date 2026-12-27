"""
crud.py: all database queries (CRUD = Create, Read, Update, Delete).

Functions here only fetch or save. They do not decide anything: rules such as
"is this order too old?" belong in services/.

How a query reads:
    db.query(Order)      SELECT * FROM orders
    .filter(a, b)        WHERE a AND b
    .order_by(x.desc())  ORDER BY x DESC (newest first)
    .first()             one object, or None if nothing matches
    .all()               a list, empty if nothing matches

Values are sent separately from the SQL text, so text typed by a user cannot
change the query (this prevents SQL injection).
"""

from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload
from models import (
    CancellationRequest,
    Order,
    RefundPolicy,
    RefundRequest,
    Shipment
)
from datetime import datetime, timezone
from decimal import Decimal


# FEWER TRIPS TO THE DATABASE
# Normally SQLAlchemy fetches order.items, order.payments and so on one by one,
# each with its own query, the first time we use them. The database is far away
# (Supabase), so every trip costs time. joinedload fetches them in the same
# query with a JOIN.
#
# Each list below holds what one service needs. If a service starts to use
# another relationship, add it here. Forgetting it is not a bug, only slower.
LOAD_SHIPMENTS = [joinedload(Order.shipments)]

LOAD_TRACKING = [
    joinedload(Order.shipments).joinedload(Shipment.tracking_events)
]

LOAD_REFUND = [
    joinedload(Order.payments),
    joinedload(Order.shipments)
]

LOAD_ORDER_DETAILS = [
    joinedload(Order.customer),
    joinedload(Order.items),
    joinedload(Order.payments),
    *LOAD_TRACKING
]

# Both the order number AND the customer must match. Someone else's order gives
# None, the same as an order that does not exist, so we never reveal that it does.
def get_order_by_number(
        db:Session,
        order_number:str,
        customer_id:int,
        lock:bool = False,
        load:list | None = None
):
    query = db.query(Order).filter(
        Order.order_number == order_number,
        Order.customer_id == customer_id
    )

    # load says what to fetch together with the order (see LOAD_ lists above)
    if load:
        query = query.options(*load)

    # Do not combine lock with load. After waiting for a lock, PostgreSQL
    # re-reads only the order, so the joined rows could be out of date.
    #
    # lock=True (SELECT ... FOR UPDATE) makes a second request for the same
    # order wait until the first one is saved. Without it, two requests sent
    # at the same moment could both pass the "already exists" check.
    if lock:
        query = query.with_for_update()

    return query.first()


# The newest cancellation request for an order, or None
def get_latest_cancellation_request(
        db:Session,
        order_id:int
):
    return db.query(CancellationRequest).filter(
        CancellationRequest.order_id == order_id
    ).order_by(
        CancellationRequest.requested_at.desc()
    ).first()


# Only call this after the customer has confirmed and the order was checked
def create_cancellation_request(
    db: Session,
    order_id: int,
    reason: str | None,
    eligibility_reason: str
):
    # Always use UTC. Python cannot compare times with and without a timezone.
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
        db.add(request)      # prepare the new row
        db.commit()          # save it (this also releases the lock)
        db.refresh(request)  # read it back, so request.id is filled in

        return request

    except Exception:
        db.rollback()        # undo, so the session can be used again
        raise                # pass the error on, do not hide it


# The policy that applies today: switched on, already started, not ended.
# If several match, the one that started most recently wins.
def get_active_refund_policy(db: Session):

    now = datetime.now(timezone.utc)

    return db.query(RefundPolicy).filter(
        RefundPolicy.is_active.is_(True),
        RefundPolicy.effective_from <= now,
        # Commas in filter() mean AND, so OR needs or_().
        # No end date means the policy is still running.
        or_(
            RefundPolicy.effective_until.is_(None),
            RefundPolicy.effective_until >= now
        )
    ).order_by(
        RefundPolicy.effective_from.desc()
    ).first()


# All refund requests, not just the latest: we need them to add up what has
# already been refunded.
def get_refund_requests_for_order(
    db: Session,
    order_id: int
):
    return db.query(RefundRequest).filter(
        RefundRequest.order_id == order_id
    ).order_by(
        RefundRequest.requested_at.desc()
    ).all()


# Records the request only. It does not send any money.
def create_refund_request(
    db: Session,
    order_id: int,
    payment_id: int,
    policy_id: int,
    requested_amount: Decimal,
    reason: str | None,
    eligibility_reason: str
):
    now = datetime.now(timezone.utc)

    request = RefundRequest(
        order_id=order_id,
        payment_id=payment_id,
        policy_id=policy_id,
        requested_amount=requested_amount,
        reason=reason,
        # Must be a value the database CHECK rule allows. "submitted" is the
        # step after "pending_confirmation", as the customer has confirmed.
        status="submitted",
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
