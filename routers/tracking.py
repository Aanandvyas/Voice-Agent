from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from services.tracking_service import get_tracking_details
from schemas import TrackingDetailsResponse

router = APIRouter(
    prefix="/tracking",
    tags=["Tracking"]
)

@router.get(
    "/{order_number}",
    response_model=TrackingDetailsResponse
)
def fetch_tracking_details(
    order_number:str,
    customer_id:int,
    db:Session = Depends(get_db)
):
    result = get_tracking_details(
        db,
        order_number,
        customer_id
    )

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    return result