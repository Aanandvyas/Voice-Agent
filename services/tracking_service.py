"""
services/tracking_service.py: answers "where is my order?".

It only reports what is stored in the database and never guesses. If something
is unknown, the value stays None and the agent should say that it is not known.
"""

from sqlalchemy.orm import Session
from crud import get_order_by_number, LOAD_TRACKING


def get_tracking_details(
    db: Session,
    order_number: str,
    customer_id: int
):
    # Step 1: Find the order and verify ownership
    order = get_order_by_number(
        db,
        order_number,
        customer_id,
        load=LOAD_TRACKING
    )

    if not order:
        return None

    # Step 2: Handle orders that have not been shipped
    if not order.shipments:
        # "not shipped yet" would wrongly suggest it is still coming
        if order.status == "cancelled":
            message = "This order was cancelled and was not shipped."
        else:
            message = "This order has not been shipped yet."

        return {
            "order_number": order.order_number,
            "order_status": order.status,
            "delivery_status": "not_shipped",
            "message": message,
            "shipments": []
        }

    # Step 3: Collect shipment and tracking information
    shipments = []

    for shipment in order.shipments:

        # Sort tracking events by event time, oldest first, so they read like
        # a story. (Order details lists them newest first.)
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
    # With several shipments there is no single status, so it stays None and
    # the status of each one is in the shipments list.
    delivery_status = (
        shipments[0]["status"] if len(shipments) == 1 else None
    )

    return {
        "order_number": order.order_number,
        "order_status": order.status,
        "delivery_status": delivery_status,
        "shipments": shipments
    }
