"""
services/refund_service.py: the rules for refunds.

    check_refund_eligibility   looks only, changes nothing
    submit_refund_request      checks again, then saves a request

An order can be refunded when ALL of these are true:
    1. it belongs to this customer
    2. it was paid
    3. every shipment has been delivered
    4. a refund policy is active
    5. it is still inside the return window
    6. the policy does not need the item sent back (not built yet)
    7. no other refund request is in progress
    8. there is money left to refund

The checks run in this order and stop at the first one that fails, so the
customer hears one clear reason.

Both return None when the order is not found (the router answers 404).

IMPORTANT: this only RECORDS the request. No money is sent from here.
"""

from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from crud import (
    LOAD_REFUND,
    get_order_by_number,
    get_active_refund_policy,
    get_refund_requests_for_order,
    create_refund_request
)


# These values must match the CHECK rules in the database (see models.py)

# partially_refunded is included because the rest can still be refunded
SUCCESSFUL_PAYMENT_STATUSES = {
    "captured",
    "partially_refunded"
}

ACTIVE_REFUND_STATUSES = {
    "pending_confirmation",
    "submitted",
    "approved",
    "processing"
}

COMPLETED_REFUND_STATUSES = {
    "completed"
}


def check_refund_eligibility(
    db: Session,
    order_number: str,
    customer_id: int
):
    # Step 1: Verify order ownership
    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        load=LOAD_REFUND
    )

    if not order:
        return None

    # Step 2: Check successful payment
    successful_payments = [
        payment
        for payment in order.payments
        if (payment.status or "").lower()
        in SUCCESSFUL_PAYMENT_STATUSES
    ]

    if not successful_payments:
        # The customer did pay, so do not say that no payment was found
        if any(
            (payment.status or "").lower() == "refunded"
            for payment in order.payments
        ):
            return {
                "order_number": order.order_number,
                "eligible": False,
                "reason": "This order has already been refunded."
            }

        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "No successful payment was found."
        }

    # Select the latest successful payment
    # key tells max() what to compare. lambda is a small function without a
    # name: for each payment p it returns the time, or 0 if there is none.
    payment = max(
        successful_payments,
        key=lambda p: (
            p.paid_at.timestamp()
            if p.paid_at else 0
        )
    )

    # Step 3: Check whether the order was delivered
    delivered_shipments = [
        shipment
        for shipment in order.shipments
        if (
            (shipment.status or "").lower() == "delivered"
            or shipment.delivered_at is not None
        )
    ]

    if not delivered_shipments:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "The order has not been delivered yet."
        }

    # A refund covers the full order, so every shipment must have arrived
    if len(delivered_shipments) < len(order.shipments):
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "Part of this order has not been delivered yet."
        }

    # Use the latest delivery date for the full order, so the return window
    # starts when the last parcel arrived
    shipment = max(
        delivered_shipments,
        key=lambda s: (
            s.delivered_at.timestamp()
            if s.delivered_at else 0
        )
    )

    delivered_at = shipment.delivered_at

    if delivered_at is None:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "Delivery date is unavailable."
        }

    # Step 4: Retrieve active refund policy
    policy = get_active_refund_policy(db)

    if not policy:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "No active refund policy was found."
        }

    # Step 5: Check return window
    return_deadline = delivered_at + timedelta(
        days=policy.return_window_days
    )

    now = datetime.now(timezone.utc)

    if now > return_deadline:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "The refund return window has expired."
        }

    # Step 6: Check whether item return is required
    # TODO: until returns are built, every policy with require_item_return=True
    # stops here, so no refund under it can be approved.
    if policy.require_item_return:
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": (
                "This policy requires item return verification. "
                "Our return verification process is not implemented yet."
            )
        }

    # Step 7: Retrieve previous refund requests
    previous_requests = get_refund_requests_for_order(
        db,
        order.id
    )

    # Prevent duplicate active refund requests
    for request in previous_requests:
        if (
            (request.status or "").lower()
            in ACTIVE_REFUND_STATUSES
        ):
            return {
                "order_number": order.order_number,
                "eligible": False,
                "reason": (
                    "You have already asked for a refund on this order, "
                    "and that request is still open."
                )
            }

    # Step 8: Calculate previously completed refunds
    # The second argument is the starting value. It keeps the result a Decimal
    # even when there is nothing to add up.
    refunded_amount = sum(
        (
            request.requested_amount or Decimal("0.00")
            for request in previous_requests
            if (
                (request.status or "").lower()
                in COMPLETED_REFUND_STATUSES
                and request.payment_id == payment.id
            )
        ),
        Decimal("0.00")
    )

    # Step 9: Calculate refundable amount
    # Example: total 1581.82, shipping 49.00 not refunded, nothing refunded
    # before -> 1532.82
    maximum_amount = Decimal(str(order.total_amount))

    if not policy.refund_shipping_fee:
        maximum_amount -= Decimal(
            str(order.shipping_fee or 0)
        )

    # Never refund more than was actually paid
    available_amount = min(
        Decimal(str(payment.amount)),
        maximum_amount
    ) - refunded_amount

    if available_amount <= Decimal("0.00"):
        return {
            "order_number": order.order_number,
            "eligible": False,
            "reason": "The available refundable amount is zero."
        }

    # Step 10: Return eligibility result
    return {
        "order_number": order.order_number,
        "eligible": True,
        "reason": "This order is eligible for a refund.",
        "payment_id": payment.id,
        "policy_id": policy.id,
        "requested_amount": available_amount
    }


def submit_refund_request(
    db: Session,
    order_number: str,
    customer_id: int,
    confirmed: bool,
    reason: str | None = None
):
    # Step 1: Verify order ownership (lock stops duplicate requests)
    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        lock=True
    )

    if not order:
        return None

    # Step 2: Check customer confirmation
    if not confirmed:
        return {
            "order_number": order_number,
            "request_id": None,
            "status": "not_confirmed",
            "message": "Refund was not confirmed. No request was created."
        }

    # Step 3: Recheck refund eligibility
    # Things may have changed since the first check. The amount also comes from
    # here and never from the caller, so nobody can ask for more.
    eligibility = check_refund_eligibility(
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

    # Step 4: Create refund request
    request = create_refund_request(
        db=db,
        order_id=order.id,
        payment_id=eligibility["payment_id"],
        policy_id=eligibility["policy_id"],
        requested_amount=eligibility["requested_amount"],
        reason=reason,
        eligibility_reason=eligibility["reason"]
    )

    # Step 5: Return structured response
    return {
        "order_number": order.order_number,
        "request_id": request.id,
        "requested_amount": request.requested_amount,
        "status": request.status,
        "message": (
            "Refund request recorded successfully. "
            "The money has not yet been refunded."
        )
    }
