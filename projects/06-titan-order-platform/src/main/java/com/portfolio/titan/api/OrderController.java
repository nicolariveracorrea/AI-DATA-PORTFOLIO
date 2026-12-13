package com.portfolio.titan.api;

import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.service.OrderResult;
import com.portfolio.titan.service.OrderService;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.support.ServletUriComponentsBuilder;
import jakarta.validation.Valid;

import java.net.URI;
import java.util.UUID;

@RestController
@RequestMapping("/api/v1/orders")
@Validated
public class OrderController {

    public static final String IDEMPOTENCY_HEADER = "Idempotency-Key";
    public static final String REPLAY_HEADER = "Idempotent-Replayed";

    private final OrderService orderService;

    public OrderController(OrderService orderService) {
        this.orderService = orderService;
    }

    @PostMapping
    public ResponseEntity<OrderResponse> createOrder(
            @RequestHeader(name = IDEMPOTENCY_HEADER)
            @NotBlank(message = "Idempotency-Key is required")
            @Size(min = 8, max = 100, message = "Idempotency-Key must have between 8 and 100 characters")
            String idempotencyKey,
            @Valid @RequestBody CreateOrderRequest request) {

        OrderResult result = orderService.createOrder(idempotencyKey, request);
        if (!result.created()) {
            return ResponseEntity.ok()
                    .header(REPLAY_HEADER, "true")
                    .body(result.order());
        }

        URI location = ServletUriComponentsBuilder.fromCurrentRequest()
                .path("/{id}")
                .buildAndExpand(result.order().id())
                .toUri();
        return ResponseEntity.created(location).body(result.order());
    }

    @GetMapping("/{orderId}")
    public OrderResponse getOrder(@PathVariable UUID orderId) {
        return orderService.getOrder(orderId);
    }
}
