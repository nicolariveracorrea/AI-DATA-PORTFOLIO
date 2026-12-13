package com.portfolio.titan.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.api.dto.OrderCreatedItem;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.domain.InventoryItemEntity;
import com.portfolio.titan.domain.InventoryRepository;
import com.portfolio.titan.domain.OrderEntity;
import com.portfolio.titan.domain.OrderLineEntity;
import com.portfolio.titan.domain.OrderRepository;
import com.portfolio.titan.domain.OutboxEventEntity;
import com.portfolio.titan.domain.OutboxEventRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * Owns the database transaction that atomically:
 * <ul>
 *   <li>re-validates and decrements Postgres stock (durable source of truth),</li>
 *   <li>inserts the order and its lines,</li>
 *   <li>inserts the order.created event in the outbox.</li>
 * </ul>
 * Redis is reserved before this transaction; if anything here fails the caller
 * releases the Redis reservation.
 */
@Service
public class OrderPersistenceService {

    private final OrderRepository orderRepository;
    private final InventoryRepository inventoryRepository;
    private final OutboxEventRepository outboxEventRepository;
    private final ObjectMapper objectMapper;

    public OrderPersistenceService(OrderRepository orderRepository,
                                   InventoryRepository inventoryRepository,
                                   OutboxEventRepository outboxEventRepository,
                                   ObjectMapper objectMapper) {
        this.orderRepository = orderRepository;
        this.inventoryRepository = inventoryRepository;
        this.outboxEventRepository = outboxEventRepository;
        this.objectMapper = objectMapper;
    }

    @Transactional
    public PersistedOrder create(String idempotencyKey, String requestHash, CreateOrderRequest request, Instant now) {
        List<String> skus = request.items().stream().map(line -> line.sku()).toList();
        List<InventoryItemEntity> locked = inventoryRepository.findAllForUpdate(skus);
        if (locked.size() != skus.size()) {
            Map<String, InventoryItemEntity> bySku = locked.stream()
                    .collect(Collectors.toMap(InventoryItemEntity::getSku, Function.identity()));
            String missing = skus.stream().filter(sku -> !bySku.containsKey(sku)).findFirst().orElse("unknown");
            throw new InventoryItemNotFoundException(missing);
        }

        Map<String, InventoryItemEntity> stockBySku = locked.stream()
                .collect(Collectors.toMap(InventoryItemEntity::getSku, Function.identity()));

        // Validate every line before mutating anything inside the transaction.
        for (var line : request.items()) {
            InventoryItemEntity item = stockBySku.get(line.sku());
            if (item.getAvailableStock() < line.quantity()) {
                throw new InsufficientStockException(line.sku(), line.quantity(), item.getAvailableStock());
            }
        }

        UUID orderId = UUID.randomUUID();
        OrderEntity order = new OrderEntity(orderId, idempotencyKey, requestHash,
                request.customerId(), "EUR", now);
        List<OrderCreatedItem> eventItems = new ArrayList<>(request.items().size());

        for (var line : request.items()) {
            InventoryItemEntity item = stockBySku.get(line.sku());
            item.setAvailableStock(item.getAvailableStock() - line.quantity(), now);
            OrderLineEntity orderLine = new OrderLineEntity(
                    UUID.randomUUID(), order, line.sku(), line.quantity(), item.getUnitPrice());
            order.addLine(orderLine);
            eventItems.add(new OrderCreatedItem(line.sku(), line.quantity(), item.getUnitPrice()));
        }

        // Flushing here surfaces the unique(idempotency_key) violation while the
        // transaction is still active, so the caller can recover by replaying
        // the order that won the race.
        orderRepository.saveAndFlush(order);

        UUID eventId = UUID.randomUUID();
        OrderCreatedEvent event = new OrderCreatedEvent(eventId, OrderCreatedEvent.TYPE, orderId,
                request.customerId(), eventItems, order.getTotalAmount(), order.getCurrency(), now);
        outboxEventRepository.save(OutboxEventEntity.pending(eventId, "ORDER", orderId,
                OrderCreatedEvent.TYPE, serialize(event), now));

        return new PersistedOrder(OrderResponse.from(order), eventId);
    }

    private String serialize(OrderCreatedEvent event) {
        try {
            return objectMapper.writeValueAsString(event);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Could not serialize order.created event", ex);
        }
    }
}
