package com.portfolio.titan.api.dto;

import com.portfolio.titan.domain.InventoryItemEntity;

import java.math.BigDecimal;
import java.time.Instant;

public record InventoryItemResponse(
        String sku,
        String name,
        String category,
        BigDecimal unitPrice,
        int availableStock,
        Instant updatedAt
) {
    public static InventoryItemResponse from(InventoryItemEntity item) {
        return new InventoryItemResponse(
                item.getSku(),
                item.getName(),
                item.getCategory(),
                item.getUnitPrice(),
                item.getAvailableStock(),
                item.getUpdatedAt());
    }
}
