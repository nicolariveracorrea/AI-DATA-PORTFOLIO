package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.domain.OrderEntity;
import com.portfolio.titan.domain.OrderRepository;
import com.portfolio.titan.metrics.TitanMetrics;
import com.portfolio.titan.stock.ReservationResult;
import com.portfolio.titan.stock.StockReservation;
import com.portfolio.titan.stock.StockStore;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;

import java.time.Clock;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

@Service
public class OrderService {

    private static final Logger log = LoggerFactory.getLogger(OrderService.class);
    private static final int MAX_WINNER_LOOKUPS = 40;
    private static final long WINNER_LOOKUP_DELAY_MS = 25L;

    private final OrderRepository orderRepository;
    private final InventoryService inventoryService;
    private final OrderPersistenceService orderPersistenceService;
    private final OrderRequestHasher requestHasher;
    private final StockStore stockStore;
    private final OutboxDispatcher outboxDispatcher;
    private final TitanMetrics metrics;
    private final Clock clock;

    public OrderService(OrderRepository orderRepository,
                        InventoryService inventoryService,
                        OrderPersistenceService orderPersistenceService,
                        OrderRequestHasher requestHasher,
                        StockStore stockStore,
                        OutboxDispatcher outboxDispatcher,
                        TitanMetrics metrics,
                        Clock clock) {
        this.orderRepository = orderRepository;
        this.inventoryService = inventoryService;
        this.orderPersistenceService = orderPersistenceService;
        this.requestHasher = requestHasher;
        this.stockStore = stockStore;
        this.outboxDispatcher = outboxDispatcher;
        this.metrics = metrics;
        this.clock = clock;
    }

    public OrderResult createOrder(String idempotencyKey, CreateOrderRequest request) {
        String requestHash = requestHasher.hash(request);

        Optional<OrderEntity> existing = orderRepository.findByIdempotencyKey(idempotencyKey);
        if (existing.isPresent()) {
            return replay(existing.get(), requestHash);
        }

        List<String> duplicateSkus = duplicateSkus(request);
        if (!duplicateSkus.isEmpty()) {
            throw new DuplicateSkuException(duplicateSkus);
        }

        List<String> skus = request.items().stream().map(line -> line.sku()).toList();
        inventoryService.requireAll(skus);

        List<StockReservation> reservations = request.items().stream()
                .map(line -> new StockReservation(line.sku(), line.quantity()))
                .toList();

        ReservationResult reservation = stockStore.reserve(reservations);
        if (!reservation.reserved()) {
            metrics.reservationRejected();
            int requested = request.items().stream()
                    .filter(line -> line.sku().equals(reservation.failingSku()))
                    .mapToInt(line -> line.quantity())
                    .findFirst()
                    .orElse(0);
            throw new InsufficientStockException(
                    reservation.failingSku(), requested, reservation.availableAtFailure());
        }

        PersistedOrder persisted;
        try {
            persisted = orderPersistenceService.create(
                    idempotencyKey, requestHash, request, clock.instant());
        } catch (DataIntegrityViolationException ex) {
            // Another concurrent request with the same idempotency key won the
            // insert race. Our reservation is not needed: the winner owns one.
            releaseQuietly(reservations);
            OrderEntity winner = awaitExistingOrder(idempotencyKey).orElseThrow(() -> ex);
            return replay(winner, requestHash);
        } catch (RuntimeException ex) {
            releaseQuietly(reservations);
            throw ex;
        }

        metrics.orderCreated();
        try {
            outboxDispatcher.dispatch(persisted.eventId());
        } catch (RuntimeException ex) {
            // The order is committed and the event is durably pending in the
            // outbox; the scheduler will retry it. Never fail the request here.
            log.warn("Immediate outbox dispatch failed for event {}; the scheduler will retry",
                    persisted.eventId(), ex);
        }
        return new OrderResult(persisted.order(), true);
    }

    public OrderResponse getOrder(UUID orderId) {
        return orderRepository.findById(orderId)
                .map(OrderResponse::from)
                .orElseThrow(() -> new OrderNotFoundException(orderId));
    }

    private OrderResult replay(OrderEntity order, String requestHash) {
        if (!order.getRequestHash().equals(requestHash)) {
            throw new IdempotencyConflictException(order.getId());
        }
        metrics.idempotentReplay();
        return new OrderResult(OrderResponse.from(order), false);
    }

    private List<String> duplicateSkus(CreateOrderRequest request) {
        Set<String> seen = new HashSet<>();
        Set<String> duplicates = new LinkedHashSet<>();
        for (var line : request.items()) {
            if (!seen.add(line.sku())) {
                duplicates.add(line.sku());
            }
        }
        return new ArrayList<>(duplicates);
    }

    private Optional<OrderEntity> awaitExistingOrder(String idempotencyKey) {
        // The unique constraint may become visible slightly after the losing
        // insert fails, depending on the database's lock/visibility behaviour.
        // This short bounded poll only runs on the rare concurrent-duplicate path.
        for (int attempt = 0; attempt < MAX_WINNER_LOOKUPS; attempt++) {
            Optional<OrderEntity> found = orderRepository.findByIdempotencyKey(idempotencyKey);
            if (found.isPresent()) {
                return found;
            }
            try {
                Thread.sleep(WINNER_LOOKUP_DELAY_MS);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                return Optional.empty();
            }
        }
        return Optional.empty();
    }

    private void releaseQuietly(List<StockReservation> reservations) {
        try {
            stockStore.release(reservations);
        } catch (RuntimeException ex) {
            log.error("Could not release Redis stock reservations {}. "
                    + "Postgres remains the source of truth and startup reconciliation will repair the counters.",
                    reservations, ex);
        }
    }
}
