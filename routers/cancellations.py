from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db

from services.cancellation_service import (
    check_cancellation_eligibility,
    submit_cancellation_request
)

from schemas import (
    CancellationEligibilityResponse,
    CancellationConfirmationRequest,
    CancellationRequestResponse
)


router = APIRouter(
    prefix="/cancellations",
    tags=["Cancellations"]
)


# Check cancellation eligibility
@router.get(
    "/{order_number}/eligibility",
    response_model=CancellationEligibilityResponse
)
def check_eligibility(
    order_number: str,
    customer_id: int,
    db: Session = Depends(get_db)
):
    result = check_cancellation_eligibility(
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


# Submit cancellation request
@router.post(
    "/{order_number}/requests",
    response_model=CancellationRequestResponse
)
def submit_request(
    order_number: str,
    customer_id: int,
    request: CancellationConfirmationRequest,
    db: Session = Depends(get_db)
):
    result = submit_cancellation_request(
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