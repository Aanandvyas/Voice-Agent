from sqlalchemy.orm import Session
from crud import get_order_by_number


def get_tracking_details(
    db: Session,
    order_number: str,
    customer_id: int
):
    # Step 1: Find the order and verify ownership
    order = get_order_by_number(db, order_number, customer_id)

    if not order:
        return None

    # Step 2: Handle orders that have not been shipped
    if not order.shipments:
        return {
            "order_number": order.order_number,
            "order_status": order.status,
            "delivery_status": "not_shipped",
            "message": "This order has not been shipped yet.",
            "shipments": []
        }

    # Step 3: Collect shipment and tracking information
    shipments = []

    for shipment in order.shipments:

        # Sort tracking events by event time
        events = sorted(
            shipment.tracking_events,
            key=lambda event: event.event_at
        )

        tracking_events = [
            {
                "status": event.status,
                "description": event.description,
                "location": event.location,
                "event_at": event.event_at
            }
            for event in events
        ]

        shipments.append({
            "carrier": shipment.carrier,
            "tracking_number": shipment.tracking_number,
            "tracking_url": shipment.tracking_url,
            "status": shipment.status,
            "estimated_delivery_at": shipment.estimated_delivery_at,
            "shipped_at": shipment.shipped_at,
            "delivered_at": shipment.delivered_at,
            "tracking_events": tracking_events
        })

    # Step 4: Return structured tracking information
    return {
        "order_number": order.order_number,
        "order_status": order.status,
        "shipments": shipments
    }