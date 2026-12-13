CREATE TABLE inventory (
    sku             VARCHAR(50)    PRIMARY KEY,
    name            VARCHAR(120)   NOT NULL,
    category        VARCHAR(60)    NOT NULL,
    unit_price      NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    available_stock INTEGER        NOT NULL CHECK (available_stock >= 0),
    version         BIGINT         NOT NULL DEFAULT 0,
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE orders (
    id              UUID           PRIMARY KEY,
    idempotency_key VARCHAR(100)   NOT NULL UNIQUE,
    request_hash    VARCHAR(64)    NOT NULL,
    customer_id     VARCHAR(60)    NOT NULL,
    status          VARCHAR(24)    NOT NULL,
    total_amount    NUMERIC(12, 2) NOT NULL,
    currency        VARCHAR(3)     NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL,
    version         BIGINT         NOT NULL DEFAULT 0
);

CREATE TABLE order_lines (
    id         UUID           PRIMARY KEY,
    order_id   UUID           NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    sku        VARCHAR(50)    NOT NULL,
    quantity   INTEGER        NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12, 2) NOT NULL,
    line_total NUMERIC(12, 2) NOT NULL,
    CONSTRAINT uq_order_line_sku UNIQUE (order_id, sku)
);

CREATE INDEX ix_order_lines_order ON order_lines (order_id);
CREATE INDEX ix_orders_status ON orders (status);

CREATE TABLE outbox_event (
    id              UUID         PRIMARY KEY,
    aggregate_type  VARCHAR(40)  NOT NULL,
    aggregate_id    UUID         NOT NULL,
    event_type      VARCHAR(60)  NOT NULL,
    payload         VARCHAR(10000) NOT NULL,
    status          VARCHAR(16)  NOT NULL,
    attempts        INTEGER      NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL,
    published_at    TIMESTAMP WITH TIME ZONE,
    last_error      VARCHAR(500)
);

CREATE INDEX ix_outbox_pending ON outbox_event (status, next_attempt_at);

CREATE TABLE processed_event (
    event_id     UUID        PRIMARY KEY,
    consumer     VARCHAR(80) NOT NULL,
    processed_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE notification (
    id         UUID         PRIMARY KEY,
    order_id   UUID         NOT NULL REFERENCES orders (id),
    type       VARCHAR(40)  NOT NULL,
    message    VARCHAR(300) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE INDEX ix_notification_order ON notification (order_id);
