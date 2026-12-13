package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.api.dto.OrderLineRequest;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.domain.OutboxEventEntity;
import com.portfolio.titan.domain.OutboxEventRepository;
import com.portfolio.titan.domain.OutboxStatus;
import com.portfolio.titan.domain.OrderRepository;
import com.portfolio.titan.support.AbstractIntegrationTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.beans.factory.annotation.Autowired;

import java.math.BigDecimal;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatExceptionOfType;

class OrderServiceIntegrationTest extends AbstractIntegrationTest {

    @Autowired
    private OrderService orderService;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private OutboxEventRepository outboxEventRepository;

    @Autowired
    private OutboxDispatcher outboxDispatcher;

    @Test
    void createsOrderReservesStockAndPublishesEvent() {
        setStock(MOUSE, 10);

        OrderResult result = orderService.createOrder("order-key-0001",
                request("customer-42", Map.of(MOUSE, 2)));

        assertThat(result.created()).isTrue();
        OrderResponse order = result.order();
        assertThat(order.status()).isEqualTo("PENDING");
        assertThat(order.customerId()).isEqualTo("customer-42");
        assertThat(order.currency()).isEqualTo("EUR");
        assertThat(order.totalAmount()).isEqualByComparingTo(new BigDecimal("99.80"));
        assertThat(order.items()).singleElement().satisfies(line -> {
            assertThat(line.sku()).isEqualTo(MOUSE);
            assertThat(line.quantity()).isEqualTo(2);
            assertThat(line.unitPrice()).isEqualByComparingTo(new BigDecimal("49.90"));
        });

        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(stockStore.available(MOUSE)).isEqualTo(8);
        assertThat(databaseStock(MOUSE)).isEqualTo(8);

        List<OutboxEventEntity> outbox = outboxEventRepository.findAll();
        assertThat(outbox).singleElement().satisfies(event -> {
            assertThat(event.getStatus()).isEqualTo(OutboxStatus.PUBLISHED);
            assertThat(event.getEventType()).isEqualTo(OrderCreatedEvent.TYPE);
            assertThat(event.getAggregateId()).isEqualTo(order.id());
            assertThat(event.getPublishedAt()).isNotNull();
        });

        assertThat(eventPublisher.events()).singleElement().satisfies(event -> {
            assertThat(event.eventId()).isNotNull();
            assertThat(event.orderId()).isEqualTo(order.id());
            assertThat(event.eventType()).isEqualTo(OrderCreatedEvent.TYPE);
            assertThat(event.customerId()).isEqualTo("customer-42");
            assertThat(event.totalAmount()).isEqualByComparingTo(new BigDecimal("99.80"));
            assertThat(event.items()).singleElement()
                    .satisfies(item -> assertThat(item.sku()).isEqualTo(MOUSE));
        });

        OrderResponse fetched = orderService.getOrder(order.id());
        assertThat(fetched).usingRecursiveComparison()
                .ignoringFields("createdAt")
                .isEqualTo(order);
    }

    @Test
    void replayedIdempotencyKeyDoesNotReserveStockTwice() {
        setStock(MOUSE, 5);
        CreateOrderRequest request = request("customer-7", Map.of(MOUSE, 2));

        OrderResult first = orderService.createOrder("replay-key-0001", request);
        OrderResult second = orderService.createOrder("replay-key-0001", request);

        assertThat(first.created()).isTrue();
        assertThat(second.created()).isFalse();
        assertThat(second.order().id()).isEqualTo(first.order().id());
        assertThat(stockStore.available(MOUSE)).isEqualTo(3);
        assertThat(databaseStock(MOUSE)).isEqualTo(3);
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(outboxEventRepository.count()).isEqualTo(1);
        assertThat(eventPublisher.events()).hasSize(1);
    }

    @Test
    void sameKeyWithDifferentPayloadIsRejected() {
        setStock(MOUSE, 10);
        OrderResult first = orderService.createOrder("conflict-key-0001",
                request("customer-7", Map.of(MOUSE, 1)));

        assertThatExceptionOfType(IdempotencyConflictException.class)
                .isThrownBy(() -> orderService.createOrder("conflict-key-0001",
                        request("customer-7", Map.of(MOUSE, 2))))
                .satisfies(ex -> assertThat(ex.getExistingOrderId()).isEqualTo(first.order().id()));

        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(stockStore.available(MOUSE)).isEqualTo(9);
        assertThat(eventPublisher.events()).hasSize(1);
    }

    @Test
    void insufficientStockLeavesOrderAndStockUntouched() {
        setStock(MOUSE, 1);

        assertThatExceptionOfType(InsufficientStockException.class)
                .isThrownBy(() -> orderService.createOrder("insufficient-key-1",
                        request("customer-7", Map.of(MOUSE, 2))))
                .satisfies(ex -> {
                    assertThat(ex.getSku()).isEqualTo(MOUSE);
                    assertThat(ex.getRequested()).isEqualTo(2);
                    assertThat(ex.getAvailable()).isEqualTo(1);
                });

        assertThat(orderRepository.count()).isZero();
        assertThat(outboxEventRepository.count()).isZero();
        assertThat(eventPublisher.events()).isEmpty();
        assertThat(stockStore.available(MOUSE)).isEqualTo(1);
        assertThat(databaseStock(MOUSE)).isEqualTo(1);
    }

    @Test
    void multiSkuReservationIsAllOrNothing() {
        setStock(KEYBOARD, 5);
        setStock(MOUSE, 1);

        assertThatExceptionOfType(InsufficientStockException.class)
                .isThrownBy(() -> orderService.createOrder("multi-key-0001",
                        request("customer-9", Map.of(KEYBOARD, 1, MOUSE, 2))))
                .satisfies(ex -> {
                    assertThat(ex.getSku()).isEqualTo(MOUSE);
                    assertThat(ex.getAvailable()).isEqualTo(1);
                });

        assertThat(stockStore.available(KEYBOARD)).isEqualTo(5);
        assertThat(stockStore.available(MOUSE)).isEqualTo(1);
        assertThat(orderRepository.count()).isZero();
    }

    @Test
    void unknownSkuIsRejectedBeforeReserving() {
        CreateOrderRequest request = new CreateOrderRequest("customer-9",
                List.of(new OrderLineRequest("TITAN-UNKNOWN", 1)));

        assertThatExceptionOfType(InventoryItemNotFoundException.class)
                .isThrownBy(() -> orderService.createOrder("unknown-key-0001", request))
                .satisfies(ex -> assertThat(ex.getSku()).isEqualTo("TITAN-UNKNOWN"));

        assertThat(eventPublisher.events()).isEmpty();
        assertThat(orderRepository.count()).isZero();
    }

    @Test
    void duplicateSkuInPayloadIsRejected() {
        CreateOrderRequest request = new CreateOrderRequest("customer-9",
                List.of(new OrderLineRequest(MOUSE, 1), new OrderLineRequest(MOUSE, 2)));

        assertThatExceptionOfType(DuplicateSkuException.class)
                .isThrownBy(() -> orderService.createOrder("duplicate-key-01", request))
                .satisfies(ex -> assertThat(ex.getSkus()).containsExactly(MOUSE));

        assertThat(orderRepository.count()).isZero();
    }

    @Test
    void missingOrderReturnsNotFound() {
        assertThatExceptionOfType(OrderNotFoundException.class)
                .isThrownBy(() -> orderService.getOrder(java.util.UUID.randomUUID()));
    }

    @Test
    @Timeout(60)
    void concurrentOrdersNeverOversell() throws Exception {
        int initialStock = 10;
        int attempts = 30;
        setStock(MOUSE, initialStock);

        ExecutorService executor = Executors.newFixedThreadPool(attempts);
        CountDownLatch ready = new CountDownLatch(attempts);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<OrderResult>> futures = new ArrayList<>(attempts);

        try {
            for (int i = 0; i < attempts; i++) {
                final int index = i;
                futures.add(executor.submit(() -> {
                    ready.countDown();
                    if (!start.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Start latch timed out");
                    }
                    return orderService.createOrder("concurrent-key-%03d".formatted(index),
                            request("buyer-" + index, Map.of(MOUSE, 1)));
                }));
            }
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            start.countDown();

            int created = 0;
            int rejected = 0;
            for (Future<OrderResult> future : futures) {
                try {
                    OrderResult result = future.get(30, TimeUnit.SECONDS);
                    assertThat(result.created()).isTrue();
                    created++;
                } catch (ExecutionException ex) {
                    if (ex.getCause() instanceof InsufficientStockException) {
                        rejected++;
                    } else {
                        throw new AssertionError("Unexpected failure", ex.getCause());
                    }
                }
            }

            assertThat(created).isEqualTo(initialStock);
            assertThat(rejected).isEqualTo(attempts - initialStock);
            assertThat(orderRepository.count()).isEqualTo(initialStock);
            assertThat(outboxEventRepository.count()).isEqualTo(initialStock);
            assertThat(eventPublisher.events()).hasSize(initialStock);
            assertThat(stockStore.available(MOUSE)).isZero();
            assertThat(databaseStock(MOUSE)).isZero();
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    @Timeout(60)
    void concurrentRequestsWithSameIdempotencyKeyCreateOneOrder() throws Exception {
        int attempts = 8;
        setStock(MOUSE, 100);
        CreateOrderRequest request = request("same-customer", Map.of(MOUSE, 1));

        ExecutorService executor = Executors.newFixedThreadPool(attempts);
        CountDownLatch ready = new CountDownLatch(attempts);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<OrderResult>> futures = new ArrayList<>(attempts);

        try {
            for (int i = 0; i < attempts; i++) {
                futures.add(executor.submit(() -> {
                    ready.countDown();
                    if (!start.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Start latch timed out");
                    }
                    return orderService.createOrder("same-key-0001", request);
                }));
            }
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            start.countDown();

            Set<java.util.UUID> ids = new HashSet<>();
            int created = 0;
            for (Future<OrderResult> future : futures) {
                OrderResult result = future.get(30, TimeUnit.SECONDS);
                ids.add(result.order().id());
                if (result.created()) {
                    created++;
                }
            }

            assertThat(ids).hasSize(1);
            assertThat(created).isEqualTo(1);
            assertThat(orderRepository.count()).isEqualTo(1);
            assertThat(outboxEventRepository.count()).isEqualTo(1);
            assertThat(eventPublisher.events()).hasSize(1);
            assertThat(stockStore.available(MOUSE)).isEqualTo(99);
            assertThat(databaseStock(MOUSE)).isEqualTo(99);
        } finally {
            executor.shutdownNow();
        }
    }

    @Test
    void failedPublicationStaysInOutboxAndIsRetried() {
        setStock(MOUSE, 5);
        eventPublisher.fail(true);

        OrderResult result = orderService.createOrder("retry-key-0001",
                request("customer-3", Map.of(MOUSE, 1)));

        assertThat(result.created()).isTrue();
        assertThat(eventPublisher.events()).isEmpty();
        assertThat(stockStore.available(MOUSE)).isEqualTo(4);

        List<OutboxEventEntity> pending = outboxEventRepository.findAll();
        assertThat(pending).singleElement().satisfies(event -> {
            assertThat(event.getStatus()).isEqualTo(OutboxStatus.PENDING);
            assertThat(event.getAttempts()).isEqualTo(1);
            assertThat(event.getLastError()).contains("Simulated broker outage");
        });

        eventPublisher.fail(false);
        boolean published = outboxDispatcher.dispatch(pending.get(0).getId());

        assertThat(published).isTrue();
        assertThat(eventPublisher.events()).hasSize(1);
        assertThat(outboxEventRepository.findById(pending.get(0).getId()))
                .get()
                .satisfies(event -> {
                    assertThat(event.getStatus()).isEqualTo(OutboxStatus.PUBLISHED);
                    assertThat(event.getPublishedAt()).isNotNull();
                });
    }

    @Test
    void outboxDispatcherBacksOffWhenBrokerIsDown() {
        setStock(MOUSE, 5);
        eventPublisher.fail(true);
        orderService.createOrder("backoff-key-0001", request("customer-3", Map.of(MOUSE, 1)));

        OutboxEventEntity event = outboxEventRepository.findAll().get(0);
        assertThat(outboxDispatcher.dispatch(event.getId())).isFalse();

        OutboxEventEntity retried = outboxEventRepository.findById(event.getId()).orElseThrow();
        assertThat(retried.getAttempts()).isEqualTo(2);
        assertThat(retried.getStatus()).isEqualTo(OutboxStatus.PENDING);
        assertThat(Duration.between(java.time.Instant.now(), retried.getNextAttemptAt()).toSeconds())
                .isBetween(1L, 61L);
    }

    private static CreateOrderRequest request(String customerId, Map<String, Integer> quantities) {
        List<OrderLineRequest> lines = quantities.entrySet().stream()
                .map(entry -> new OrderLineRequest(entry.getKey(), entry.getValue()))
                .toList();
        return new CreateOrderRequest(customerId, lines);
    }
}
