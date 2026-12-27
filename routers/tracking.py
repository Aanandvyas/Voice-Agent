"""
routers/tracking.py: the URLs for delivery tracking.

A router only handles HTTP: read the request, call the service, return the
answer. The rules are in services/tracking_service.py.

    GET /tracking/{order_number}?customer_id=1

See routers/orders.py for how FastAPI fills in the function arguments.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_read_db
from services.tracking_service import get_tracking_details
from schemas import CustomerId, TrackingDetailsResponse

router = APIRouter(
    prefix="/tracking",
    tags=["Tracking"]
)

@router.get(
    "/{order_number}",
    response_model=TrackingDetailsResponse
)
def fetch_tracking_details(
    order_number: str,
    customer_id: CustomerId,
    db: Session = Depends(get_read_db)
):
    result = get_tracking_details(
        db,
        order_number,
        customer_id
    )

    # The service returns None when there is no such order for this customer
    if not result:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    return result
