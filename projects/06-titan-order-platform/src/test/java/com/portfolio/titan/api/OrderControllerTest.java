package com.portfolio.titan.api;

import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.InventoryItemResponse;
import com.portfolio.titan.api.dto.OrderLineResponse;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.api.error.GlobalExceptionHandler;
import com.portfolio.titan.service.IdempotencyConflictException;
import com.portfolio.titan.service.InsufficientStockException;
import com.portfolio.titan.service.InvalidStockAdjustmentException;
import com.portfolio.titan.service.InventoryItemNotFoundException;
import com.portfolio.titan.service.InventoryService;
import com.portfolio.titan.service.OrderNotFoundException;
import com.portfolio.titan.service.OrderResult;
import com.portfolio.titan.service.OrderService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import static org.hamcrest.Matchers.containsString;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@WebMvcTest(controllers = {OrderController.class, InventoryController.class})
@Import(GlobalExceptionHandler.class)
class OrderControllerTest {

    private static final UUID ORDER_ID = UUID.fromString("11111111-2222-3333-4444-555555555555");
    private static final String VALID_BODY = """
            {"customerId":"customer-1","items":[{"sku":"TITAN-MOUSE","quantity":2}]}
            """;

    @Autowired
    private MockMvc mockMvc;

    @MockBean
    private OrderService orderService;

    @MockBean
    private InventoryService inventoryService;

    @Test
    void createsOrderAndReturns201WithLocation() throws Exception {
        when(orderService.createOrder(eq("idem-key-0001"), any(CreateOrderRequest.class)))
                .thenReturn(new OrderResult(orderResponse("PENDING"), true));

        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", containsString("/api/v1/orders/" + ORDER_ID)))
                .andExpect(jsonPath("$.id").value(ORDER_ID.toString()))
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.currency").value("EUR"))
                .andExpect(jsonPath("$.totalAmount").value(99.80))
                .andExpect(jsonPath("$.items[0].sku").value("TITAN-MOUSE"))
                .andExpect(jsonPath("$.items[0].quantity").value(2));

        verify(orderService).createOrder(eq("idem-key-0001"), any(CreateOrderRequest.class));
    }

    @Test
    void replayReturns200WithExplicitHeader() throws Exception {
        when(orderService.createOrder(eq("idem-key-0001"), any(CreateOrderRequest.class)))
                .thenReturn(new OrderResult(orderResponse("PENDING"), false));

        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isOk())
                .andExpect(header().string(OrderController.REPLAY_HEADER, "true"))
                .andExpect(jsonPath("$.id").value(ORDER_ID.toString()));
    }

    @Test
    void rejectsEmptyItemsWithProblemDetails() throws Exception {
        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"customerId":"customer-1","items":[]}
                                """))
                .andExpect(status().isBadRequest())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.title").value("Validation failed"))
                .andExpect(jsonPath("$.status").value(400))
                .andExpect(jsonPath("$.errors").isNotEmpty());
    }

    @Test
    void rejectsInvalidLineQuantity() throws Exception {
        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"customerId":"customer-1","items":[{"sku":"TITAN-MOUSE","quantity":0}]}
                                """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.title").value("Validation failed"));
    }

    @Test
    void requiresIdempotencyHeader() throws Exception {
        mockMvc.perform(post("/api/v1/orders")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isBadRequest())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.title").value("Missing header"));
    }

    @Test
    void rejectsTooShortIdempotencyKey() throws Exception {
        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "short")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.title").value("Validation failed"));
    }

    @Test
    void returns409WhenStockIsInsufficient() throws Exception {
        when(orderService.createOrder(eq("idem-key-0001"), any(CreateOrderRequest.class)))
                .thenThrow(new InsufficientStockException("TITAN-MOUSE", 2, 1));

        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isConflict())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_PROBLEM_JSON))
                .andExpect(jsonPath("$.title").value("Insufficient stock"))
                .andExpect(jsonPath("$.sku").value("TITAN-MOUSE"))
                .andExpect(jsonPath("$.requested").value(2))
                .andExpect(jsonPath("$.available").value(1));
    }

    @Test
    void returns409WhenIdempotencyKeyReusedWithDifferentPayload() throws Exception {
        when(orderService.createOrder(eq("idem-key-0001"), any(CreateOrderRequest.class)))
                .thenThrow(new IdempotencyConflictException(ORDER_ID));

        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(VALID_BODY))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.title").value("Idempotency conflict"))
                .andExpect(jsonPath("$.existingOrderId").value(ORDER_ID.toString()));
    }

    @Test
    void rejectsMalformedJson() throws Exception {
        mockMvc.perform(post("/api/v1/orders")
                        .header(OrderController.IDEMPOTENCY_HEADER, "idem-key-0001")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{not-json"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.title").value("Malformed request"));
    }

    @Test
    void getsOrderById() throws Exception {
        when(orderService.getOrder(ORDER_ID)).thenReturn(orderResponse("CONFIRMED"));

        mockMvc.perform(get("/api/v1/orders/{id}", ORDER_ID))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.id").value(ORDER_ID.toString()))
                .andExpect(jsonPath("$.status").value("CONFIRMED"));
    }

    @Test
    void returns404ForUnknownOrder() throws Exception {
        UUID unknown = UUID.randomUUID();
        when(orderService.getOrder(unknown)).thenThrow(new OrderNotFoundException(unknown));

        mockMvc.perform(get("/api/v1/orders/{id}", unknown))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.title").value("Order not found"))
                .andExpect(jsonPath("$.orderId").value(unknown.toString()));
    }

    @Test
    void rejectsInvalidOrderUuid() throws Exception {
        mockMvc.perform(get("/api/v1/orders/not-a-uuid"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.title").value("Invalid parameter"));
    }

    @Test
    void listsInventory() throws Exception {
        when(inventoryService.listInventory()).thenReturn(List.of(inventoryResponse()));

        mockMvc.perform(get("/api/v1/inventory"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].sku").value("TITAN-MOUSE"))
                .andExpect(jsonPath("$[0].availableStock").value(200));
    }

    @Test
    void adjustsStock() throws Exception {
        when(inventoryService.adjustStock("TITAN-MOUSE", 5)).thenReturn(inventoryResponse());

        mockMvc.perform(post("/api/v1/inventory/{sku}/adjustments", "TITAN-MOUSE")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"delta":5}
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sku").value("TITAN-MOUSE"))
                .andExpect(jsonPath("$.availableStock").value(200));
    }

    @Test
    void rejectsZeroStockAdjustment() throws Exception {
        when(inventoryService.adjustStock("TITAN-MOUSE", 0))
                .thenThrow(new InvalidStockAdjustmentException("delta must not be zero"));

        mockMvc.perform(post("/api/v1/inventory/{sku}/adjustments", "TITAN-MOUSE")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"delta":0}
                                """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.title").value("Invalid stock adjustment"));
    }

    @Test
    void returns404ForUnknownInventoryItem() throws Exception {
        when(inventoryService.adjustStock("TITAN-NOPE", 1))
                .thenThrow(new InventoryItemNotFoundException("TITAN-NOPE"));

        mockMvc.perform(post("/api/v1/inventory/{sku}/adjustments", "TITAN-NOPE")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"delta":1}
                                """))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.sku").value("TITAN-NOPE"));
    }

    private static OrderResponse orderResponse(String status) {
        return new OrderResponse(
                ORDER_ID,
                "customer-1",
                status,
                "EUR",
                new BigDecimal("99.80"),
                Instant.parse("2026-01-02T10:15:30Z"),
                List.of(new OrderLineResponse("TITAN-MOUSE", 2,
                        new BigDecimal("49.90"), new BigDecimal("99.80"))));
    }

    private static InventoryItemResponse inventoryResponse() {
        return new InventoryItemResponse(
                "TITAN-MOUSE",
                "TITAN Wireless Mouse Pro",
                "Peripherals",
                new BigDecimal("49.90"),
                200,
                Instant.parse("2026-01-02T10:15:30Z"));
    }
}
