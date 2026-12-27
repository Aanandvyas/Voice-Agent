-- setup/schema.sql: creates all 11 tables in an EMPTY database.
--
-- How to use it: Supabase > SQL Editor > paste this whole file > Run.
-- Then run "python seed.py" in the project folder to add the sample data.
--
-- BEGIN and COMMIT make it all or nothing: if one line fails, nothing is
-- created and you can simply run it again.
--
-- models.py describes the same tables in Python. Change one, change both.

BEGIN;

-- 1. CUSTOMERS
CREATE TABLE customers (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(255),
    phone VARCHAR(20),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CHECK (email IS NOT NULL OR phone IS NOT NULL)
);

CREATE UNIQUE INDEX uq_customers_email
ON customers (LOWER(email))
WHERE email IS NOT NULL;


-- 2. ORDERS
CREATE TABLE orders (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_number VARCHAR(40) NOT NULL UNIQUE,
    customer_id BIGINT NOT NULL REFERENCES customers(id),

    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending', 'confirmed', 'processing',
            'shipped', 'delivered', 'cancelled'
        )),

    currency CHAR(3) NOT NULL DEFAULT 'INR',
    subtotal NUMERIC(12,2) NOT NULL CHECK (subtotal >= 0),
    tax_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
    shipping_fee NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (shipping_fee >= 0),
    discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
    total_amount NUMERIC(12,2) NOT NULL CHECK (total_amount >= 0),

    shipping_name VARCHAR(150),
    shipping_phone VARCHAR(20),
    shipping_address_line1 VARCHAR(255),
    shipping_address_line2 VARCHAR(255),
    shipping_city VARCHAR(100),
    shipping_state VARCHAR(100),
    shipping_postal_code VARCHAR(20),
    shipping_country_code CHAR(2) DEFAULT 'IN',

    placed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 3. ORDER ITEMS
CREATE TABLE order_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    product_sku VARCHAR(80),
    product_name VARCHAR(200) NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12,2) NOT NULL CHECK (unit_price >= 0),
    line_total NUMERIC(12,2)
        GENERATED ALWAYS AS (quantity * unit_price) STORED
);


-- 4. PAYMENTS
CREATE TABLE payments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    provider VARCHAR(50) NOT NULL,
    provider_payment_id VARCHAR(150),
    amount NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
    currency CHAR(3) NOT NULL DEFAULT 'INR',

    status VARCHAR(25) NOT NULL
        CHECK (status IN (
            'pending', 'authorized', 'captured', 'failed',
            'partially_refunded', 'refunded', 'voided'
        )),

    paid_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX uq_provider_payment
ON payments (provider, provider_payment_id)
WHERE provider_payment_id IS NOT NULL;


-- 5. SHIPMENTS
CREATE TABLE shipments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    carrier VARCHAR(100),
    tracking_number VARCHAR(150),
    tracking_url TEXT,

    status VARCHAR(30) NOT NULL DEFAULT 'label_created'
        CHECK (status IN (
            'label_created', 'picked_up', 'in_transit',
            'out_for_delivery', 'delivered', 'exception', 'returned'
        )),

    estimated_delivery_at TIMESTAMPTZ,
    shipped_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 6. TRACKING EVENTS
CREATE TABLE tracking_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shipment_id BIGINT NOT NULL REFERENCES shipments(id),
    event_code VARCHAR(50),
    status VARCHAR(50) NOT NULL,
    description TEXT,
    location VARCHAR(200),
    event_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 7. REFUND POLICIES
CREATE TABLE refund_policies (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    policy_name VARCHAR(150) NOT NULL,
    return_window_days INTEGER NOT NULL CHECK (return_window_days >= 0),
    require_item_return BOOLEAN NOT NULL DEFAULT TRUE,
    refund_shipping_fee BOOLEAN NOT NULL DEFAULT FALSE,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_until TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    CHECK (
        effective_until IS NULL OR effective_until > effective_from
    )
);


-- 8. REFUND REQUESTS
CREATE TABLE refund_requests (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    payment_id BIGINT REFERENCES payments(id),
    policy_id BIGINT REFERENCES refund_policies(id),

    requested_amount NUMERIC(12,2) NOT NULL
        CHECK (requested_amount > 0),

    reason TEXT,

    status VARCHAR(30) NOT NULL DEFAULT 'pending_confirmation'
        CHECK (status IN (
            'pending_confirmation', 'submitted', 'approved',
            'rejected', 'processing', 'completed', 'failed'
        )),

    is_eligible BOOLEAN,
    eligibility_reason TEXT,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    customer_confirmed_at TIMESTAMPTZ,
    external_refund_id VARCHAR(150),
    processed_at TIMESTAMPTZ
);


-- 9. CANCELLATION REQUESTS
CREATE TABLE cancellation_requests (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id BIGINT NOT NULL REFERENCES orders(id),
    reason TEXT,

    status VARCHAR(30) NOT NULL DEFAULT 'pending_confirmation'
        CHECK (status IN (
            'pending_confirmation', 'confirmed', 'processing',
            'completed', 'rejected', 'failed'
        )),

    is_eligible BOOLEAN,
    eligibility_reason TEXT,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    customer_confirmed_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);


-- INDEXES FOR COMMON QUERIES
CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_order_items_order ON order_items(order_id);
CREATE INDEX idx_payments_order ON payments(order_id);
CREATE INDEX idx_shipments_order ON shipments(order_id);
CREATE INDEX idx_tracking_shipment_time
ON tracking_events(shipment_id, event_at DESC);
CREATE INDEX idx_refunds_order ON refund_requests(order_id);
CREATE INDEX idx_cancellations_order ON cancellation_requests(order_id);

-- Prevent multiple active cancellation requests for an order.
CREATE UNIQUE INDEX uq_active_cancellation
ON cancellation_requests(order_id)
WHERE status IN (
    'pending_confirmation', 'confirmed', 'processing'
);


-- 10. CONVERSATION SESSIONS (one chat with the agent)
CREATE TABLE conversation_sessions (
    session_id UUID PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(id) ON DELETE CASCADE,

    status VARCHAR(20) NOT NULL
        CHECK (status IN ('active', 'closed', 'expired')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);


-- 11. CONVERSATION MESSAGES
CREATE TABLE conversation_messages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id UUID NOT NULL
        REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
    sequence_no INTEGER NOT NULL,
    message JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_session_sequence UNIQUE (session_id, sequence_no)
);

CREATE INDEX idx_conversation_messages_session
ON conversation_messages (session_id, sequence_no);


-- SECURITY
-- Supabase can also offer every table through its own public web API. Row
-- Level Security without any policy blocks that API completely. Our backend
-- is not affected, because it connects as the owner of the tables.
ALTER TABLE customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
ALTER TABLE shipments ENABLE ROW LEVEL SECURITY;
ALTER TABLE tracking_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE refund_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE refund_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE cancellation_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation_messages ENABLE ROW LEVEL SECURITY;

COMMIT;
