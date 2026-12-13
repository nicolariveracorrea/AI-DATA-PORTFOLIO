package com.portfolio.titan.api.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;

public record OrderLineRequest(
        @NotBlank(message = "sku is required")
        @Pattern(regexp = "[A-Z0-9-]{3,50}", message = "sku must use uppercase letters, digits and dashes (3-50 chars)")
        String sku,

        @Min(value = 1, message = "quantity must be at least 1")
        @Max(value = 1000, message = "quantity must be at most 1000")
        int quantity
) {
}
