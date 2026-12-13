package com.portfolio.titan.api.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;

public record AdjustStockRequest(
        @NotNull(message = "delta is required")
        @Min(value = -100000, message = "delta must be at least -100000")
        @Max(value = 100000, message = "delta must be at most 100000")
        Integer delta
) {
}
