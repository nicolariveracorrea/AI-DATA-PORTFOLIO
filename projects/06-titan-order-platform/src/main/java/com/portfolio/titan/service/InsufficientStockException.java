package com.portfolio.titan.service;

public class InsufficientStockException extends RuntimeException {

    private final String sku;
    private final long requested;
    private final long available;

    public InsufficientStockException(String sku, long requested, long available) {
        super("Insufficient stock for %s: requested %d, available %d".formatted(sku, requested, available));
        this.sku = sku;
        this.requested = requested;
        this.available = available;
    }

    public String getSku() {
        return sku;
    }

    public long getRequested() {
        return requested;
    }

    public long getAvailable() {
        return available;
    }
}
