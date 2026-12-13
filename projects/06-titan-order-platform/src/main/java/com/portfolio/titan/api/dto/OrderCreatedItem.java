package com.portfolio.titan.api.dto;

import java.math.BigDecimal;

public record OrderCreatedItem(
        String sku,
        int quantity,
        BigDecimal unitPrice
) {
}
