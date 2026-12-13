package com.portfolio.titan.api.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Size;

import java.util.List;

public record CreateOrderRequest(
        @NotBlank(message = "customerId is required")
        @Size(max = 60, message = "customerId must have at most 60 characters")
        String customerId,

        @NotEmpty(message = "items must contain at least one line")
        @Size(max = 50, message = "items must contain at most 50 lines")
        List<@Valid OrderLineRequest> items
) {
}
