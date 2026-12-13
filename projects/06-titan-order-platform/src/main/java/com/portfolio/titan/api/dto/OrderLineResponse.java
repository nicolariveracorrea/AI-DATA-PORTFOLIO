package com.portfolio.titan.api.dto;

import java.math.BigDecimal;

public record OrderLineResponse(
        String sku,
        int quantity,
        BigDecimal unitPrice,
        BigDecimal lineTotal
) {
}
