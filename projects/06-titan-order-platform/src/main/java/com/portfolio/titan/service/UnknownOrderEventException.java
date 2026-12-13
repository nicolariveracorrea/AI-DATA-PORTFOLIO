package com.portfolio.titan.service;

import java.util.UUID;

public class UnknownOrderEventException extends RuntimeException {

    private final UUID orderId;

    public UnknownOrderEventException(UUID orderId) {
        super("Order %s referenced by the event does not exist".formatted(orderId));
        this.orderId = orderId;
    }

    public UUID getOrderId() {
        return orderId;
    }
}
