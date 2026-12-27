"""
routers/refunds.py: the URLs for refunds.

A router only handles HTTP: read the request, call the service, return the
answer. The rules are in services/refund_service.py.

    GET  /refunds/{order_number}/eligibility    only looks, changes nothing
    POST /refunds/{order_number}/requests       creates a request

The voice agent should call GET first, tell the customer the result, ask "shall
I go ahead?", and only then call POST with confirmed=true.

"Not eligible" and "not confirmed" are normal answers, so they return 200 with a
status and a message. Read the status, do not rely on the 200 alone. Only an
unknown order returns 404.

See routers/orders.py for how FastAPI fills in the function arguments.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db, get_read_db

from services.refund_service import (
    check_refund_eligibility,
    submit_refund_request
)

from schemas import (
    CustomerId,
    RefundEligibilityResponse,
    RefundConfirmationRequest,
    RefundRequestResponse
)


router = APIRouter(
    prefix="/refunds",
    tags=["Refunds"]
)


# Step 1: check refund eligibility
@router.get(
    "/{order_number}/eligibility",
    response_model=RefundEligibilityResponse
)
def check_eligibility(
    order_number: str,
    customer_id: CustomerId,
    db: Session = Depends(get_read_db)
):
    result = check_refund_eligibility(
        db,
        order_number,
        customer_id
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    return result


# Step 2: submit refund request. request holds the JSON body, already checked by
# Pydantic, so request.confirmed is sure to be True or False.
@router.post(
    "/{order_number}/requests",
    response_model=RefundRequestResponse
)
def submit_request(
    order_number: str,
    customer_id: CustomerId,
    request: RefundConfirmationRequest,
    db: Session = Depends(get_db)
):
    result = submit_refund_request(
        db=db,
        order_number=order_number,
        customer_id=customer_id,
        confirmed=request.confirmed,
        reason=request.reason
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    return result
