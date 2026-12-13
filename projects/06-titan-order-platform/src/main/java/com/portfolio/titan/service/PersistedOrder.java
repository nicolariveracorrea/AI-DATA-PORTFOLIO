package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.OrderResponse;

import java.util.UUID;

public record PersistedOrder(OrderResponse order, UUID eventId) {
}
