from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from services.order_service import get_order_details
from schemas import OrderDetailsResponse


router = APIRouter(
    prefix="/orders",
    tags=["Orders"]
)


@router.get(
    "/{order_number}",
    response_model=OrderDetailsResponse
)
def fetch_order_details(
    order_number: str,
    customer_id: int,
    db: Session = Depends(get_db)
):
    result = get_order_details(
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