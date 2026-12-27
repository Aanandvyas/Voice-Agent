"""
routers/orders.py: the URLs for order details.

A router only handles HTTP: read the request, call the service, return the
answer. The rules are in services/order_service.py.

    GET /orders/{order_number}?customer_id=1

HOW FASTAPI FILLS IN THE FUNCTION ARGUMENTS
-------------------------------------------
    order_number    from the URL path, because {order_number} is in the route
    customer_id     from the part after ?, because it is not in the path
    request         from the JSON body, because its type is a Pydantic schema
                    (see routers/refunds.py)
    db              from get_read_db(), because of Depends. FastAPI opens the
                    session before the function and closes it afterwards.

response_model checks the answer and removes any field not in the schema.

SECURITY: customer_id is not proof of who is calling. Anyone can type another
number. Before going live, take it from a verified login instead.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_read_db
from services.order_service import get_order_details
from schemas import CustomerId, OrderDetailsResponse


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
    customer_id: CustomerId,
    db: Session = Depends(get_read_db)
):
    result = get_order_details(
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
