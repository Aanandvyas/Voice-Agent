"""
models.py: Python classes that mirror the PostgreSQL tables.

THE BIG PICTURE
---------------
SQLAlchemy is an ORM (Object Relational Mapper). It lets us work with rows as
Python objects instead of writing SQL by hand:

    one class      = one table          (Order         -> orders)
    one attribute  = one column         (Order.status  -> orders.status)
    one instance   = one row            (Order(...)    -> a single order)

HOW THE TABLES CONNECT
----------------------
    Customer
      └── Order                       one customer has many orders
            ├── OrderItem             one order has many items
            ├── Payment               one order has many payments (e.g. a retry)
            ├── Shipment              one order has many shipments (split delivery)
            │     └── TrackingEvent   one shipment has many tracking updates
            ├── RefundRequest         also points to a Payment and a RefundPolicy
            └── CancellationRequest

    Customer
      └── ConversationSession           one customer has many chats with the agent
            └── ConversationMessage     one chat has many messages

WHO OWNS THE RULES
------------------
The tables were created by the SQL schema, not by this file. These classes only
describe tables that already exist. The CHECK rules (such as "quantity > 0" or
the allowed status values) and the extra indexes live in the database, so they
are written here as comments. PostgreSQL still enforces them: breaking one
raises an IntegrityError when the data is sent.

If you change a column in the database, change it here too. SQLAlchemy does not
check that the two match, so a mismatch only shows up when a query fails.

IDEAS USED ALL OVER THIS FILE
-----------------------------
primary_key=True
    The unique id of the row. PostgreSQL generates it (GENERATED ALWAYS AS
    IDENTITY), so never pass an id when creating an object. PostgreSQL already
    indexes primary keys, so index=True is not needed.

nullable=False
    Same as NOT NULL. A column without it may be empty (None in Python).

server_default=...
    Tells SQLAlchemy that the DATABASE fills this in when we give no value.
    It matters: without it, SQLAlchemy sends an explicit NULL for a missing
    value, which skips the database default and fails on NOT NULL columns.

ForeignKey("orders.id")
    A real database column holding the id of a row in another table. It uses
    the TABLE name ("orders"), not the class name.

relationship("Order", back_populates="items")
    NOT a database column. It is a Python shortcut that follows the foreign
    key, so we can write item.order or order.items instead of a JOIN. It uses
    the CLASS name ("Order"), in quotes so that the class can be defined later
    in the file.

back_populates
    Joins the two sides of a relationship so they stay in sync. Its value must
    be the exact attribute name on the OTHER class:

        Order.items      -> back_populates="order"   (OrderItem.order)
        OrderItem.order  -> back_populates="items"   (Order.items)

    A typo here is not caught when the file is imported. It fails the first
    time any model is used, and then EVERY model stops working.

NAMING
    Classes are CamelCase (Order). Attributes are snake_case (customer_id).
    Plural names hold a list (order.payments), singular names hold one object
    (payment.order).
"""

import uuid

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

# Every model inherits from Base. That is how SQLAlchemy learns about the class
# and can look up names such as "Order" inside relationship().
from database import Base


# 1. CUSTOMERS: who placed the order
class Customer(Base):
    __tablename__ = "customers"

    id = Column(BigInteger, primary_key=True)
    full_name = Column(String(150), nullable=False)

    # Both are optional on their own, but the database requires at least one,
    # so that we can always reach or look up the customer.
    #
    # Emails are unique ignoring upper/lower case (index on LOWER(email)).
    # When searching, compare the same way:
    #     func.lower(Customer.email) == email.lower()
    email = Column(String(255))
    phone = Column(String(20))

    # timezone=True matches TIMESTAMPTZ. It stores an exact moment, so times
    # stay correct whichever timezone the server or customer is in.
    # func.now() runs NOW() in the database, not in Python.
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    # customer.orders -> list of Order objects
    orders = relationship("Order", back_populates="customer")


# 2. ORDERS: the central table, almost everything else points here
class Order(Base):
    __tablename__ = "orders"

    # id is for internal links between tables.
    # order_number is the one a customer sees and reads out to the agent.
    id = Column(BigInteger, primary_key=True)
    order_number = Column(String(40), unique=True, nullable=False)

    customer_id = Column(
        BigInteger,
        ForeignKey("customers.id"),
        nullable=False
    )

    # Allowed: pending, confirmed, processing, shipped, delivered, cancelled
    status = Column(String(20), nullable=False, server_default="pending")

    # Money
    # Numeric(12, 2) means 12 digits in total, 2 of them after the decimal
    # point, so the largest value is 9999999999.99. Numeric gives Python
    # Decimal values, which are exact. Never use Float for money: 0.1 + 0.2
    # does not equal 0.3 in floating point.
    #
    # The database does NOT check that the total adds up. Our code has to do:
    #     total = subtotal + tax_amount + shipping_fee - discount_amount
    currency = Column(CHAR(3), nullable=False, server_default="INR")
    subtotal = Column(Numeric(12, 2), nullable=False)
    # text("0") means "use this as raw SQL", so the default is the number 0.
    tax_amount = Column(Numeric(12, 2), nullable=False, server_default=text("0"))
    shipping_fee = Column(Numeric(12, 2), nullable=False, server_default=text("0"))
    discount_amount = Column(Numeric(12, 2), nullable=False, server_default=text("0"))
    total_amount = Column(Numeric(12, 2), nullable=False)

    # Shipping address
    # Stored on the order itself, as a snapshot from the time of purchase. If
    # the customer moves house later, old orders still show where they went.
    shipping_name = Column(String(150))
    shipping_phone = Column(String(20))
    shipping_address_line1 = Column(String(255))
    shipping_address_line2 = Column(String(255))
    shipping_city = Column(String(100))
    shipping_state = Column(String(100))
    shipping_postal_code = Column(String(20))
    shipping_country_code = Column(CHAR(2), server_default="IN")

    placed_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
    # server_default sets the time on INSERT, onupdate refreshes it on UPDATE.
    # The database has no trigger for this, so an UPDATE run outside
    # SQLAlchemy (for example in pgAdmin) will not change updated_at.
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now()
    )

    # order.customer is one object. The other three are lists, oldest first.
    customer = relationship("Customer", back_populates="orders")
    items = relationship(
        "OrderItem",
        back_populates="order",
        order_by="OrderItem.id"
    )
    payments = relationship(
        "Payment",
        back_populates="order",
        order_by="Payment.id"
    )
    shipments = relationship(
        "Shipment",
        back_populates="order",
        order_by="Shipment.id"
    )


# 3. ORDER ITEMS: the products inside an order
class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(BigInteger, primary_key=True)
    order_id = Column(
        BigInteger,
        ForeignKey("orders.id"),
        nullable=False
    )

    # Name and price are copied here at purchase time, like the address above,
    # so later price changes do not rewrite old orders.
    product_sku = Column(String(80))
    product_name = Column(String(200), nullable=False)
    quantity = Column(Integer, nullable=False)  # must be more than 0
    unit_price = Column(Numeric(12, 2), nullable=False)

    # Calculated by PostgreSQL. persisted=True matches STORED: the result is
    # saved on disk. Read it, but never set it, or the INSERT will fail.
    line_total = Column(
        Numeric(12, 2),
        Computed("quantity * unit_price", persisted=True)
    )

    order = relationship("Order", back_populates="items")


# 4. PAYMENTS: each attempt to pay for an order
class Payment(Base):
    __tablename__ = "payments"

    id = Column(BigInteger, primary_key=True)
    order_id = Column(
        BigInteger,
        ForeignKey("orders.id"),
        nullable=False
    )

    # provider is the gateway (e.g. "razorpay") and provider_payment_id is the
    # id it gave us. The pair is unique in the database, so the same gateway
    # payment cannot be saved twice, for example if a webhook is sent twice.
    provider = Column(String(50), nullable=False)
    provider_payment_id = Column(String(150))

    amount = Column(Numeric(12, 2), nullable=False)
    currency = Column(CHAR(3), nullable=False, server_default="INR")

    # Allowed: pending, authorized, captured, failed, partially_refunded,
    # refunded, voided
    # "authorized" = money is reserved, "captured" = money was actually taken.
    # There is no default, so our code must always set a status.
    status = Column(String(25), nullable=False)

    # paid_at stays empty until the payment succeeds.
    # created_at is when we started the attempt.
    paid_at = Column(DateTime(timezone=True))
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    order = relationship("Order", back_populates="payments")


# 5. SHIPMENTS: a package sent for an order
class Shipment(Base):
    __tablename__ = "shipments"

    # Two separate columns: id identifies this shipment, order_id says which
    # order it belongs to. Every model needs its own primary key, and SQLAlchemy
    # refuses to load a class without one.
    id = Column(BigInteger, primary_key=True)
    order_id = Column(
        BigInteger,
        ForeignKey("orders.id"),
        nullable=False
    )

    carrier = Column(String(100))
    tracking_number = Column(String(150))
    tracking_url = Column(Text)  # Text has no length limit, URLs can be long

    # Allowed: label_created, picked_up, in_transit, out_for_delivery,
    # delivered, exception, returned
    status = Column(String(30), nullable=False, server_default="label_created")

    # estimated_delivery_at is a prediction. The next two are what really
    # happened, and stay empty until then.
    estimated_delivery_at = Column(DateTime(timezone=True))
    shipped_at = Column(DateTime(timezone=True))
    delivered_at = Column(DateTime(timezone=True))

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now()
    )

    order = relationship("Order", back_populates="shipments")

    # order_by returns the newest event first, so
    # shipment.tracking_events[0] is the latest update (if there are any).
    tracking_events = relationship(
        "TrackingEvent",
        back_populates="shipment",
        order_by="TrackingEvent.event_at.desc()"
    )


# 6. TRACKING EVENTS: the history of one shipment
# Shipment.status holds the current state. This table keeps every step that led
# to it, so add a new row for each update instead of editing an old one.
class TrackingEvent(Base):
    __tablename__ = "tracking_events"

    id = Column(BigInteger, primary_key=True)
    shipment_id = Column(
        BigInteger,
        ForeignKey("shipments.id"),
        nullable=False
    )

    event_code = Column(String(50))  # the carrier's own code, if it sends one
    # Free text from the carrier. Unlike Shipment.status, there is no fixed list.
    status = Column(String(50), nullable=False)
    description = Column(Text)
    location = Column(String(200))

    # event_at is when it happened. created_at is when we saved it, which can
    # be later. Use event_at when telling a customer about it.
    event_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    shipment = relationship("Shipment", back_populates="tracking_events")


# 7. REFUND POLICIES: the rules used to decide if a refund is allowed
# Keeping the rules in a table means they can change without changing code.
class RefundPolicy(Base):
    __tablename__ = "refund_policies"

    id = Column(BigInteger, primary_key=True)
    policy_name = Column(String(150), nullable=False)
    return_window_days = Column(Integer, nullable=False)

    # Yes/no rules, so Boolean (True/False) and not Integer. PostgreSQL does
    # not accept a number for a BOOLEAN column.
    require_item_return = Column(
        Boolean, nullable=False, server_default=text("true")
    )
    refund_shipping_fee = Column(
        Boolean, nullable=False, server_default=text("false")
    )

    # The period in which the policy applies. An empty effective_until means
    # it has no end date.
    effective_from = Column(DateTime(timezone=True), nullable=False)
    effective_until = Column(DateTime(timezone=True))
    is_active = Column(Boolean, nullable=False, server_default=text("true"))


# 8. REFUND REQUESTS: a customer asking for money back
class RefundRequest(Base):
    __tablename__ = "refund_requests"

    id = Column(BigInteger, primary_key=True)
    order_id = Column(
        BigInteger,
        ForeignKey("orders.id"),
        nullable=False
    )

    # Optional, because the payment and policy may not be known yet when the
    # request is first created.
    payment_id = Column(BigInteger, ForeignKey("payments.id"))
    policy_id = Column(BigInteger, ForeignKey("refund_policies.id"))

    # Must be more than 0. The database does not compare it with the amount
    # paid, so our code must check that we never refund too much.
    requested_amount = Column(Numeric(12, 2), nullable=False)
    reason = Column(Text)

    # Allowed: pending_confirmation, submitted, approved, rejected,
    # processing, completed, failed
    # It starts at pending_confirmation so that a voice agent mishearing
    # something cannot trigger a refund: the customer has to confirm first.
    status = Column(
        String(30),
        nullable=False,
        server_default="pending_confirmation"
    )

    # Three possible values: None = not checked yet, True = allowed,
    # False = not allowed. So test "is_eligible is None", not "not is_eligible".
    is_eligible = Column(Boolean)
    eligibility_reason = Column(Text)

    # Each step has its own time, which gives a history of the request.
    requested_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
    customer_confirmed_at = Column(DateTime(timezone=True))
    external_refund_id = Column(String(150))  # id from the payment provider
    processed_at = Column(DateTime(timezone=True))

    # One-way relationships: refund.order works, but order.refund_requests does
    # not exist. To get that, add a relationship on Order and use
    # back_populates on both sides.
    order = relationship("Order")
    payment = relationship("Payment")
    policy = relationship("RefundPolicy")


# 9. CANCELLATION REQUESTS: a customer asking to cancel an order
# Works like RefundRequest. The database allows only ONE active request per
# order (pending_confirmation, confirmed or processing). A second one raises an
# IntegrityError, so look for an active request before creating a new one.
class CancellationRequest(Base):
    __tablename__ = "cancellation_requests"

    id = Column(BigInteger, primary_key=True)
    order_id = Column(
        BigInteger,
        ForeignKey("orders.id"),
        nullable=False
    )
    reason = Column(Text)

    # Allowed: pending_confirmation, confirmed, processing, completed,
    # rejected, failed
    status = Column(
        String(30),
        nullable=False,
        server_default="pending_confirmation"
    )

    # None = not checked yet, same as in RefundRequest.
    is_eligible = Column(Boolean)
    eligibility_reason = Column(Text)

    requested_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
    customer_confirmed_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))

    order = relationship("Order")


# 10. CONVERSATION SESSIONS: one chat between a customer and the voice agent
# Stored in the database, so a chat survives when the server restarts. (The
# dictionary in agent/session_manager.py is lost each time.)
#
# Careful with the word "session": this is a CHAT session. The "db" object from
# database.py is a DATABASE session. They have nothing to do with each other.
class ConversationSession(Base):
    __tablename__ = "conversation_sessions"

    # A UUID is a long random id, such as 7f3c9a52-... Unlike 1, 2, 3 it cannot
    # be guessed, which matters because this id is sent to the caller.
    #
    # default= runs in Python, server_default= runs in the database. Write
    # uuid.uuid4 without (): SQLAlchemy then calls it for every new row. With
    # (), it would run once and give every session the same id.
    session_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Who owns the chat. Always check this before showing any messages.
    # ondelete="CASCADE": deleting a customer also deletes their chats.
    # BigInteger, because customers.id is a BIGINT.
    customer_id = Column(
        BigInteger,
        ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False
    )

    status = Column(String(20), nullable=False, default="active")

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )
    # Only changes when this row is updated. Adding a message creates a row in
    # the other table, so our code must also update the session.
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now()
    )

    # No default: our code must set it, for example now + 30 minutes. Nothing
    # happens by itself at that time, so our code must also compare it with now.
    expires_at = Column(DateTime(timezone=True), nullable=False)

    # session.messages is a list in the order of the chat.
    # cascade="all, delete-orphan": deleting a session with db.delete() also
    # deletes its messages, and so does removing a message from this list.
    messages = relationship(
        "ConversationMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.sequence_no"
    )


# 11. CONVERSATION MESSAGES: every message in a chat, one per row
# Example: 0 user, 1 assistant (asks for a tool), 2 tool result, 3 assistant
class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    # Rules that cover more than one column go in __table_args__. It must be a
    # tuple, so keep the comma after the last item.
    __table_args__ = (
        # The same position cannot be used twice in one chat. If two messages
        # are saved at the same moment, one gets an IntegrityError.
        UniqueConstraint(
            "session_id",
            "sequence_no",
            name="uq_session_sequence"
        ),
        # Makes loading one chat in order fast
        Index(
            "idx_conversation_messages_session",
            "session_id",
            "sequence_no"
        ),
    )

    id = Column(BigInteger, primary_key=True)
    session_id = Column(
        UUID(as_uuid=True),
        ForeignKey("conversation_sessions.session_id", ondelete="CASCADE"),
        nullable=False
    )

    # Position in the chat: 0, 1, 2... Our code sets it. Do not sort by
    # created_at instead: messages saved together get exactly the same time.
    sequence_no = Column(Integer, nullable=False)

    # The whole message as JSON, in the format the AI model expects. A text
    # column could not keep tool calls. In Python it is a normal dict:
    #     {"role": "user", "content": "Where is my order?"}
    # Changing a value inside the dict is NOT noticed by SQLAlchemy. Assign a
    # whole new dict instead.
    message = Column(JSONB, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    session = relationship("ConversationSession", back_populates="messages")
