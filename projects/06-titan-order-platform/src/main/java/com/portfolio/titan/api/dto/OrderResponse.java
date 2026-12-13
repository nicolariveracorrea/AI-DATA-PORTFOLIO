package com.portfolio.titan.api.dto;

import com.portfolio.titan.domain.OrderEntity;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

public record OrderResponse(
        UUID id,
        String customerId,
        String status,
        String currency,
        BigDecimal totalAmount,
        Instant createdAt,
        List<OrderLineResponse> items
) {
    public static OrderResponse from(OrderEntity order) {
        return new OrderResponse(
                order.getId(),
                order.getCustomerId(),
                order.getStatus().name(),
                order.getCurrency(),
                order.getTotalAmount(),
                order.getCreatedAt(),
                order.getLines().stream()
                        .map(line -> new OrderLineResponse(
                                line.getSku(),
                                line.getQuantity(),
                                line.getUnitPrice(),
                                line.getLineTotal()))
                        .toList());
    }
}
