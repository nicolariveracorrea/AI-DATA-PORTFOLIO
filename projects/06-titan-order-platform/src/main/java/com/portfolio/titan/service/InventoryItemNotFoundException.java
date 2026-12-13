package com.portfolio.titan.service;

public class InventoryItemNotFoundException extends RuntimeException {

    private final String sku;

    public InventoryItemNotFoundException(String sku) {
        super("Inventory item %s was not found".formatted(sku));
        this.sku = sku;
    }

    public String getSku() {
        return sku;
    }
}
