from database import SessionLocal
from models import Customer

from services.cancellation_service import (
    submit_cancellation_request
)

db = SessionLocal()

try:
    customer = db.query(Customer).filter(
        Customer.email == "asha.rao@example.com"
    ).first()

    result = submit_cancellation_request(
        db=db,
        order_number="ORD-1001",
        customer_id=customer.id,
        confirmed=True,
        reason="Ordered by mistake"
    )

    print("\nCANCELLATION REQUEST")
    print(result)

finally:
    db.close()