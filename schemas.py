from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
from decimal import Decimal


# Customer information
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

class CancellationEligibilityResponse(BaseModel):
    order_number: str
    eligible: bool
    reason: str


class CancellationConfirmationRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = Field(
        default=None,
        max_length=500
    )


class CancellationRequestResponse(BaseModel):
    order_number: str
    request_id: Optional[int] = None
    status: str
    message: str