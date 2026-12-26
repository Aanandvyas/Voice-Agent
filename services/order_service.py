from sqlalchemy.orm import Session

from crud import get_order_by_number


def get_order_details(
    db: Session,
    order_number: str,
    customer_id: int
):

    order = get_order_by_number(
        db,
        order_number,
        customer_id
    )

    if not order:
        return None

    return {
        "order_number": order.order_number,
        "status": order.status,
        "currency": order.currency,
        "total_amount": order.total_amount,

        "customer": {
            "name": order.customer.full_name
        },

        "items": [
            {
                "product_name": item.product_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": item.line_total
            }
            for item in order.items
        ],

        "payments": [
            {
                "status": payment.status,
                "amount": payment.amount,
                "provider": payment.provider
            }
            for payment in order.payments
        ],

        "shipments": [
            {
                "status": shipment.status,
                "tracking_number": shipment.tracking_number,
                "tracking_url": shipment.tracking_url,

                "tracking_events": [
                    {
                        "status": event.status,
                        "description": event.description,
                        "location": event.location
                    }
                    for event in shipment.tracking_events
                ]
            }
            for shipment in order.shipments
        ]
    }