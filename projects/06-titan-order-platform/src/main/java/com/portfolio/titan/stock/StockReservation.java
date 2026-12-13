package com.portfolio.titan.stock;

public record StockReservation(String sku, int quantity) {

    public StockReservation {
        if (sku == null || sku.isBlank()) {
            throw new IllegalArgumentException("sku must not be blank");
        }
        if (quantity <= 0) {
            throw new IllegalArgumentException("quantity must be positive");
        }
    }
}
