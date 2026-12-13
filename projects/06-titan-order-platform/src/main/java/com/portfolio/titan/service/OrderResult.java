package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.OrderResponse;

public record OrderResult(OrderResponse order, boolean created) {
}
