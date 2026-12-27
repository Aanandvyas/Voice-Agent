"""
services/order_service.py: collects everything about one order.

Turns database objects into plain dictionaries that match OrderDetailsResponse
in schemas.py. The keys must have the same names as the fields there.

order.items, order.payments and so on come from the relationships in models.py.
LOAD_ORDER_DETAILS fetches them together with the order, in one query.
"""

from sqlalchemy.orm import Session

from crud import get_order_by_number, LOAD_ORDER_DETAILS


def get_order_details(
    db: Session,
    order_number: str,
    customer_id: int
):

    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        load=LOAD_ORDER_DETAILS
    )

    # None tells the router to answer 404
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

        # [ {...} for item in order.items ] builds one dictionary per item
        "items": [
            {
                "product_name": item.product_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": item.line_total
            }
            for item in order.items
        ],

        # All attempts, including failed ones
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
                "carrier": shipment.carrier,
                "tracking_number": shipment.tracking_number,
                "tracking_url": shipment.tracking_url,
                "status": shipment.status,
                "estimated_delivery_at": shipment.estimated_delivery_at,
                "shipped_at": shipment.shipped_at,
                "delivered_at": shipment.delivered_at,

                # Newest first (set by order_by in models.py)
                "tracking_events": [
                    {
                        "status": event.status,
                        "description": event.description,
                        "location": event.location,
                        "event_at": event.event_at
                    }
                    for event in shipment.tracking_events
                ]
            }
            for shipment in order.shipments
        ]
    }
