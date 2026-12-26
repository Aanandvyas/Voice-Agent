from sqlalchemy.orm import Session
from models import Order

def get_order_by_number(
        db:Session,
        order_number:str,
        customer_id:int
):
    return db.query(Order).filter(
        Order.order_number == order_number,
        Order.customer_id == customer_id
    ).first()