package com.portfolio.titan.service;

import java.util.UUID;

public class IdempotencyConflictException extends RuntimeException {

    private final UUID existingOrderId;

    public IdempotencyConflictException(UUID existingOrderId) {
        super("The Idempotency-Key was already used with a different request payload");
        this.existingOrderId = existingOrderId;
    }

    public UUID getExistingOrderId() {
        return existingOrderId;
    }
}
