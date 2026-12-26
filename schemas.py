"""
schemas.py: the shape of the data that goes IN and OUT of the API (Pydantic).

WHY DO WE HAVE BOTH models.py AND schemas.py?
---------------------------------------------
They look alike but protect two different doors:

                 models.py (SQLAlchemy)       schemas.py (Pydantic)
    Describes    tables in the database       JSON in the API
    Sits between Python and PostgreSQL        Python and the caller
    Its job      load and save rows           check and filter data
    Example      Order.customer_id            OrderDetailsResponse.items

Think of a restaurant. models.py is the kitchen store room: everything we have.
schemas.py is the menu: what a customer may ask for, and what we serve.

Why not use one class for both?
    1. Safety.  The orders table holds the phone number and address. The
                response schema does not list them, so they are never sent.
    2. Checks.  A bad request is refused with a clear 422 error before our code
                runs. SQLAlchemy does not check input like that.
    3. Freedom. A column can be renamed without breaking apps that use the API.
    4. Shape.   One response can combine many tables (order + items +
                payments), and some data is not in a table at all, such as
                "confirmed" or "eligible".

HOW TO READ A SCHEMA
--------------------
    name: str                      required
    name: Optional[str] = None     may be missing or null
    items: List[SomeSchema]        a list of other schemas

    ...Request  = what the caller sends us
    ...Response = what we send back

If a service forgets an Optional field, there is no error: the API just returns
null. So if a value is always null, check the dictionary in the service first.

Decimal values are sent as text ("872.64"), so no digits are lost.
"""

from fastapi import Query
from pydantic import BaseModel, Field
from typing import Annotated, Optional, List
from datetime import datetime
from decimal import Decimal


# The customer_id in the URL (?customer_id=1), used by every router.
# It must be above 0 and fit in a PostgreSQL BIGINT, or the query would crash.
CustomerId = Annotated[int, Query(gt=0, le=9223372036854775807)]


# ---------- Orders and tracking ----------

# Customer information. Only the name: phone and email are left out on purpose.
class CustomerResponse(BaseModel):
    name: str


# Order item information
class OrderItemResponse(BaseModel):
    product_name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


# Payment information
class PaymentResponse(BaseModel):
    status: str
    amount: Decimal
    provider: str


# Tracking event information
class TrackingEventResponse(BaseModel):
    status: str
    description: Optional[str] = None
    location: Optional[str] = None
    event_at: Optional[datetime] = None


# Shipment information
class ShipmentResponse(BaseModel):
    carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    tracking_url: Optional[str] = None
    status: str
    estimated_delivery_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    tracking_events: List[TrackingEventResponse]


# Complete order response
class OrderDetailsResponse(BaseModel):
    order_number: str
    status: str
    currency: str
    total_amount: Decimal
    customer: CustomerResponse
    items: List[OrderItemResponse]
    payments: List[PaymentResponse]
    shipments: List[ShipmentResponse]


# Complete tracking response
class TrackingDetailsResponse(BaseModel):
    order_number: str
    order_status: str
    delivery_status: Optional[str] = None
    message: Optional[str] = None
    shipments: List[ShipmentResponse]


# ---------- Cancellations ----------
# Two steps: first ask "is it allowed?", then send the customer's confirmation.

# Step 1, answer: can this order be cancelled, and why (not)?
class CancellationEligibilityResponse(BaseModel):
    order_number: str
    eligible: bool
    reason: str


# Step 2, what the caller sends. confirmed has no default, so it can never be
# assumed: leaving it out gives a 422 error.
class CancellationConfirmationRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = Field(
        default=None,
        max_length=500
    )


# Step 2, answer. request_id is null when no request was created.
class CancellationRequestResponse(BaseModel):
    order_number: str
    request_id: Optional[int] = None
    status: str
    message: str


# ---------- Refunds ----------
# Same two steps as cancellations, plus the amount of money.

# Step 1, answer. The last three are only filled in when eligible is true.
class RefundEligibilityResponse(BaseModel):
    order_number: str
    eligible: bool
    reason: str

    payment_id: Optional[int] = None
    policy_id: Optional[int] = None
    requested_amount: Optional[Decimal] = None


# Step 2, what the caller sends
class RefundConfirmationRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = Field(
        default=None,
        max_length=500
    )


# Step 2, answer
class RefundRequestResponse(BaseModel):
    order_number: str
    request_id: Optional[int] = None
    requested_amount: Optional[Decimal] = None
    status: str
    message: str
