"""
services/cancellation_service.py: the rules for cancelling an order.

    check_cancellation_eligibility   looks only, changes nothing
    submit_cancellation_request      checks again, then saves a request

An order can be cancelled when it is pending or confirmed, nothing has been
shipped, and there is no active cancellation request.

Both return None when the order is not found (the router answers 404).

IMPORTANT: this only RECORDS the request. orders.status does not change here.
Another process still has to cancel the order.
"""

from sqlalchemy.orm import Session

from crud import (
    LOAD_SHIPMENTS,
    get_order_by_number,
    get_latest_cancellation_request,
    create_cancellation_request
)


# Values in { } without a colon are a set: a list without duplicates that is
# quick to search with "in".

# To also allow cancelling while the order is being packed, add "processing"
CANCELLABLE_ORDER_STATUSES = {
    "pending",
    "confirmed"
}

SHIPPED_STATUSES = {
    "shipped",
    "in_transit",
    "out_for_delivery",
    "delivered"
}

# Same list as the uq_active_cancellation index in the database
ACTIVE_CANCELLATION_STATUSES = {
    "pending_confirmation",
    "confirmed",
    "processing"
}


def check_cancellation_eligibility(
    db: Session,
    order_number: str,
    customer_id: int
):
    # Step 1: Find order and verify ownership
    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        load=LOAD_SHIPMENTS
    )

    if not order:
        return None

    # Step 2: Check current order status
    order_status = (order.status or "").lower()

    if order_status in {"cancelled", "canceled"}:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "This order has already been cancelled."
        }

    if order_status not in CANCELLABLE_ORDER_STATUSES:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "This order is not eligible for cancellation."
        }

    # Step 3: Check shipment status
    # A second safety check, in case a parcel has left but the order status
    # was not updated.
    for shipment in order.shipments:

        shipment_status = (shipment.status or "").lower()

        if (
            shipment_status in SHIPPED_STATUSES
            or shipment.shipped_at is not None
            or shipment.delivered_at is not None
        ):
            return {
                "order_number": order.order_number,
                "eligible": False,
                "reason": "This order has already been shipped."
            }

    # Step 4: Check existing cancellation request
    existing_request = get_latest_cancellation_request(
        db,
        order.id
    )

    if (
        existing_request
        and existing_request.status.lower()
        in ACTIVE_CANCELLATION_STATUSES
    ):
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": (
                "You have already asked to cancel this order, "
                "and that request is still open."
            )
        }

    # Step 5: Order is eligible
    return {
        "order_number": order.order_number,
        "eligible": True,
        "reason": "This order is eligible for cancellation."
    }


def submit_cancellation_request(
    db: Session,
    order_number: str,
    customer_id: int,
    confirmed: bool,
    reason: str | None = None
):
    # Step 1: Verify customer ownership (lock stops duplicate requests)
    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        lock=True
    )

    if not order:
        return None

    # Step 2: Check explicit customer confirmation
    if not confirmed:
        return {
            "order_number": order_number,
            "request_id": None,
            "status": "not_confirmed",
            "message": "Cancellation was not confirmed. No request was created."
        }

    # Step 3: Recheck eligibility before creating the request
    # Time has passed since the first check, and the order may have shipped.
    # Never trust that the caller did the check.
    eligibility = check_cancellation_eligibility(
        db,
        order_number,
        customer_id
    )

    if not eligibility["eligible"]:
        return {
            "order_number": order_number,
            "request_id": None,
            "status": "not_eligible",
            "message": eligibility["reason"]
        }

    # Step 4: Create the cancellation request
    request = create_cancellation_request(
        db=db,
        order_id=order.id,
        reason=reason,
        eligibility_reason=eligibility["reason"]
    )

    # Step 5: Return structured response
    return {
        "order_number": order.order_number,
        "request_id": request.id,
        "status": request.status,
        "message": (
            "Cancellation request recorded successfully. "
            "The order has not yet been cancelled."
        )
    }
