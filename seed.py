"""
seed.py: fills the database with sample data for testing the voice agent.

Run it from the project folder:   python seed.py

- It only ADDS rows. It never edits or deletes anything.
- Running it twice is safe: if the sample data exists, it stops.
- Everything is saved in one transaction, so if any row fails, nothing is saved.
- Everything is easy to say and hear: short order numbers and round prices.
- All customers are made up. The phone numbers and emails are not real.

Each order covers a different situation the agent has to handle:

    1001  pending, not paid yet        can be cancelled
    1002  processing, paid             cancellation waiting for customer to confirm
    1003  shipped, in transit          "where is my order?"
    1004  delivered 2 days ago         inside the 10 day refund window
    1005  delivered 40 days ago        refund rejected, window has passed
    1006  cancelled                    cancellation done, money returned
    1007  shipped, out for delivery    first payment failed, second one worked
    1008  delivered, two items         one item refunded (partial refund)
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func

from database import SessionLocal, engine
from models import (
    CancellationRequest,
    Customer,
    Order,
    OrderItem,
    Payment,
    RefundPolicy,
    RefundRequest,
    Shipment,
    TrackingEvent,
)

NOW = datetime.now(timezone.utc)


def ago(days=0, hours=0):
    """A time in the past. Dates are relative to the day you run the script."""
    return NOW - timedelta(days=days, hours=hours)


def make_order(number, customer, status, placed_at, items, city, state, pin,
               shipping_fee="0", discount="0"):
    """
    Build an order with its items and work out the totals.

    items is a list of (sku, name, quantity, unit_price).
    Prices are strings so that Decimal keeps them exact.
    """
    subtotal = sum(Decimal(price) * qty for _, _, qty, price in items)
    tax = (subtotal * Decimal("0.18")).quantize(Decimal("0.01"))  # sample 18% tax
    fee, off = Decimal(shipping_fee), Decimal(discount)

    return Order(
        order_number=number,
        customer=customer,  # SQLAlchemy fills in customer_id for us
        status=status,
        subtotal=subtotal,
        tax_amount=tax,
        shipping_fee=fee,
        discount_amount=off,
        total_amount=subtotal + tax + fee - off,
        shipping_name=customer.full_name,
        shipping_phone=customer.phone,
        shipping_address_line1="12 Sample Street",
        shipping_city=city,
        shipping_state=state,
        shipping_postal_code=pin,
        placed_at=placed_at,
        # line_total is left out because PostgreSQL calculates it.
        items=[
            OrderItem(product_sku=sku, product_name=name, quantity=qty,
                      unit_price=Decimal(price))
            for sku, name, qty, price in items
        ],
    )


def add_payment(order, ref, status, created_at, paid=True):
    """Add a payment for the full order amount and return it."""
    payment = Payment(
        provider="razorpay",
        provider_payment_id=ref,
        amount=order.total_amount,
        status=status,
        created_at=created_at,
        paid_at=created_at if paid else None,
    )
    order.payments.append(payment)
    return payment


def add_shipment(order, tracking_number, status, events, eta, delivered_at=None):
    """
    Add a shipment and its history.

    events is a list of (status, description, location, time), oldest first.
    """
    order.shipments.append(Shipment(
        carrier="Sample Express",
        tracking_number=tracking_number,
        tracking_url=f"https://example.com/track/{tracking_number}",
        status=status,
        shipped_at=events[0][3],
        estimated_delivery_at=eta,
        delivered_at=delivered_at,
        tracking_events=[
            TrackingEvent(event_code=code.upper(), status=code, description=text,
                          location=place, event_at=when)
            for code, text, place, when in events
        ],
    ))


def build_sample_data():
    """Create all the objects. Nothing is sent to the database here."""

    # Refund policies: one in use, one that has expired
    policy = RefundPolicy(
        policy_name="10 day returns",
        return_window_days=10,
        # True would block every refund, because returning items is not built yet
        require_item_return=False,
        effective_from=ago(days=180),
    )
    old_policy = RefundPolicy(
        policy_name="Old 30 day returns",
        return_window_days=30,
        refund_shipping_fee=True,
        effective_from=ago(days=700),
        effective_until=ago(days=180),
        is_active=False,
    )

    # Customers: one has no phone and one has no email, as the schema allows
    asha = Customer(full_name="Asha Rao", email="asha.rao@example.com", phone="+910000000001")
    rohan = Customer(full_name="Rohan Mehta", email="rohan.mehta@example.com", phone="+910000000002")
    meera = Customer(full_name="Meera Nair", email=None, phone="+910000000003")
    kabir = Customer(full_name="Kabir Singh", email="kabir.singh@example.com", phone=None)
    divya = Customer(full_name="Divya Iyer", email="divya.iyer@example.com", phone="+910000000005")

    # 1001: just placed, payment not finished
    o1 = make_order("1001", asha, "pending", ago(hours=2),
                    [("MUG", "Coffee Mug", 2, "300")],
                    "Bengaluru", "Karnataka", "560001", shipping_fee="50")
    add_payment(o1, "pay_sample_1001", "pending", ago(hours=2), paid=False)

    # 1002: paid, customer asked to cancel but has not confirmed yet
    o2 = make_order("1002", rohan, "processing", ago(days=1),
                    [("HEADPHONES", "Headphones", 1, "2500")],
                    "Mumbai", "Maharashtra", "400001")
    add_payment(o2, "pay_sample_1002", "captured", ago(days=1))
    cancel_open = CancellationRequest(
        order=o2,
        reason="Ordered the wrong colour",
        is_eligible=True,
        eligibility_reason="Order has not been shipped yet",
        requested_at=ago(hours=1),
    )  # status is left out, so the database sets pending_confirmation

    # 1003: on the way
    o3 = make_order("1003", meera, "shipped", ago(days=4),
                    [("BACKPACK", "Backpack", 1, "1800"),
                     ("BOTTLE", "Water Bottle", 1, "600")],
                    "Kochi", "Kerala", "682001", discount="200")
    add_payment(o3, "pay_sample_1003", "captured", ago(days=4))
    add_shipment(o3, "5003", "in_transit", [
        ("picked_up", "Package picked up", "Bengaluru", ago(days=2)),
        ("in_transit", "Arrived at sorting centre", "Coimbatore", ago(hours=20)),
    ], eta=NOW + timedelta(days=1))

    # 1004: delivered recently, a refund should be allowed
    o4 = make_order("1004", asha, "delivered", ago(days=6),
                    [("LAMP", "Desk Lamp", 1, "1300")],
                    "Bengaluru", "Karnataka", "560001", shipping_fee="50")
    add_payment(o4, "pay_sample_1004", "captured", ago(days=6))
    add_shipment(o4, "5004", "delivered", [
        ("picked_up", "Package picked up", "Chennai", ago(days=4)),
        ("out_for_delivery", "Out for delivery", "Bengaluru", ago(days=2, hours=5)),
        ("delivered", "Delivered to customer", "Bengaluru", ago(days=2)),
    ], eta=ago(days=2), delivered_at=ago(days=2))

    # 1005: delivered long ago, so the refund was rejected
    o5 = make_order("1005", kabir, "delivered", ago(days=45),
                    [("SHOES", "Running Shoes", 1, "3300")],
                    "Delhi", "Delhi", "110001")
    p5 = add_payment(o5, "pay_sample_1005", "captured", ago(days=45))
    add_shipment(o5, "5005", "delivered", [
        ("picked_up", "Package picked up", "Jaipur", ago(days=43)),
        ("delivered", "Delivered to customer", "Delhi", ago(days=40)),
    ], eta=ago(days=40), delivered_at=ago(days=40))
    refund_rejected = RefundRequest(
        order=o5, payment=p5, policy=policy,
        requested_amount=o5.subtotal + o5.tax_amount,
        reason="Shoes do not fit",
        status="rejected",
        is_eligible=False,
        eligibility_reason="Delivered more than 10 days before the request",
        requested_at=ago(days=5),
        customer_confirmed_at=ago(days=5),
        processed_at=ago(days=5),
    )

    # 1006: cancelled before shipping, money returned
    o6 = make_order("1006", divya, "cancelled", ago(days=10),
                    [("KEYBOARD", "Keyboard", 1, "4500")],
                    "Chennai", "Tamil Nadu", "600001")
    add_payment(o6, "pay_sample_1006", "refunded", ago(days=10))
    cancel_done = CancellationRequest(
        order=o6,
        reason="Found a better price",
        status="completed",
        is_eligible=True,
        eligibility_reason="Order had not been shipped",
        requested_at=ago(days=9),
        customer_confirmed_at=ago(days=9),
        completed_at=ago(days=8),
    )

    # 1007: two payments for one order, arriving today
    o7 = make_order("1007", rohan, "shipped", ago(days=3),
                    [("CHARGER", "Phone Charger", 2, "900")],
                    "Mumbai", "Maharashtra", "400001")
    add_payment(o7, "pay_sample_1007a", "failed", ago(days=3, hours=1), paid=False)
    add_payment(o7, "pay_sample_1007b", "captured", ago(days=3))
    add_shipment(o7, "5007", "out_for_delivery", [
        ("picked_up", "Package picked up", "Pune", ago(days=2)),
        ("in_transit", "Arrived at local hub", "Mumbai", ago(hours=12)),
        ("out_for_delivery", "Out for delivery", "Mumbai", ago(hours=2)),
    ], eta=NOW + timedelta(hours=4))

    # 1008: two items bought, one of them refunded
    o8 = make_order("1008", divya, "delivered", ago(days=14),
                    [("TSHIRT", "T-Shirt", 1, "800"),
                     ("RAINCOAT", "Raincoat", 1, "2200")],
                    "Chennai", "Tamil Nadu", "600001")
    p8 = add_payment(o8, "pay_sample_1008", "partially_refunded", ago(days=14))
    add_shipment(o8, "5008", "delivered", [
        ("picked_up", "Package picked up", "Hyderabad", ago(days=12)),
        ("delivered", "Delivered to customer", "Chennai", ago(days=9)),
    ], eta=ago(days=9), delivered_at=ago(days=9))
    refund_done = RefundRequest(
        order=o8, payment=p8, policy=policy,
        requested_amount=Decimal("944.00"),  # T-Shirt 800 + 18% tax
        reason="T-shirt arrived damaged",
        status="completed",
        is_eligible=True,
        eligibility_reason="Requested within 10 days of delivery",
        requested_at=ago(days=7),
        customer_confirmed_at=ago(days=7),
        external_refund_id="rfnd_sample_1008",
        processed_at=ago(days=5),
    )

    # Customers, items, payments and shipments are not listed here. They are
    # linked to an order, so SQLAlchemy saves them together with it.
    return [policy, old_policy, o1, o2, o3, o4, o5, o6, o7, o8,
            cancel_open, cancel_done, refund_rejected, refund_done]


def main():
    db = SessionLocal()
    try:
        # Look for a sample customer, because an email can exist only once
        exists = db.query(Customer).filter(
            func.lower(Customer.email) == "asha.rao@example.com"
        ).first()
        if exists:
            print("Sample data already exists, nothing was added.")
            return

        db.add_all(build_sample_data())
        db.commit()  # everything is saved here, all at once

        print("Sample data added. Rows now in each table:")
        for model in (Customer, Order, OrderItem, Payment, Shipment, TrackingEvent,
                      RefundPolicy, RefundRequest, CancellationRequest):
            print(f"  {model.__tablename__:<24}{db.query(model).count()}")
    except Exception:
        db.rollback()  # undo everything if any row failed
        raise
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    main()
