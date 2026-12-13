package com.portfolio.titan.api.dto;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * Integration event published to RabbitMQ and also stored in the transactional
 * outbox. The eventId is the deduplication key used by consumers.
 */
public record OrderCreatedEvent(
        UUID eventId,
        String eventType,
        UUID orderId,
        String customerId,
        List<OrderCreatedItem> items,
        BigDecimal totalAmount,
        String currency,
        Instant occurredAt
) {
    public static final String TYPE = "order.created";
}
