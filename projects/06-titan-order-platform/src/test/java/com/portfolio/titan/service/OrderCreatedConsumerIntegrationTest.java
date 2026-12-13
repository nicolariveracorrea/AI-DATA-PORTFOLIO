package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.CreateOrderRequest;
import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.api.dto.OrderLineRequest;
import com.portfolio.titan.api.dto.OrderResponse;
import com.portfolio.titan.domain.NotificationRepository;
import com.portfolio.titan.domain.OrderEntity;
import com.portfolio.titan.domain.OrderRepository;
import com.portfolio.titan.domain.OrderStatus;
import com.portfolio.titan.domain.ProcessedEventRepository;
import com.portfolio.titan.support.AbstractIntegrationTest;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;
import org.springframework.beans.factory.annotation.Autowired;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatExceptionOfType;

class OrderCreatedConsumerIntegrationTest extends AbstractIntegrationTest {

    @Autowired
    private OrderService orderService;

    @Autowired
    private OrderCreatedConsumer consumer;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private ProcessedEventRepository processedEventRepository;

    @Autowired
    private NotificationRepository notificationRepository;

    @Test
    void confirmsOrderAndCreatesOneNotification() {
        setStock(MOUSE, 5);
        OrderResponse order = orderService.createOrder("consumer-key-0001",
                request(MOUSE, 2)).order();
        OrderCreatedEvent event = eventPublisher.events().get(0);

        consumer.onOrderCreated(event);

        OrderEntity stored = orderRepository.findById(order.id()).orElseThrow();
        assertThat(stored.getStatus()).isEqualTo(OrderStatus.CONFIRMED);
        assertThat(processedEventRepository.existsById(event.eventId())).isTrue();
        assertThat(notificationRepository.countByOrderId(order.id())).isEqualTo(1);
        assertThat(notificationRepository.findAllByOrderId(order.id()))
                .singleElement()
                .satisfies(notification -> {
                    assertThat(notification.getType()).isEqualTo("ORDER_CONFIRMED");
                    assertThat(notification.getMessage()).contains(order.id().toString());
                });
    }

    @Test
    void duplicateDeliveryIsIdempotent() {
        setStock(MOUSE, 5);
        OrderResponse order = orderService.createOrder("consumer-key-0002",
                request(MOUSE, 1)).order();
        OrderCreatedEvent event = eventPublisher.events().get(0);

        consumer.onOrderCreated(event);
        consumer.onOrderCreated(event);
        consumer.onOrderCreated(event);

        assertThat(orderRepository.findById(order.id()).orElseThrow().getStatus())
                .isEqualTo(OrderStatus.CONFIRMED);
        assertThat(processedEventRepository.count()).isEqualTo(1);
        assertThat(notificationRepository.countByOrderId(order.id())).isEqualTo(1);
    }

    @Test
    void unknownOrderIsRejectedWithoutRequeue() {
        OrderCreatedEvent event = new OrderCreatedEvent(
                UUID.randomUUID(),
                OrderCreatedEvent.TYPE,
                UUID.randomUUID(),
                "ghost",
                List.of(),
                null,
                "EUR",
                Instant.now());

        assertThatExceptionOfType(AmqpRejectAndDontRequeueException.class)
                .isThrownBy(() -> consumer.onOrderCreated(event));

        assertThat(processedEventRepository.count()).isZero();
    }

    @Test
    void malformedEventIsRejectedWithoutRequeue() {
        assertThatExceptionOfType(AmqpRejectAndDontRequeueException.class)
                .isThrownBy(() -> consumer.onOrderCreated(null));

        OrderCreatedEvent wrongType = new OrderCreatedEvent(
                UUID.randomUUID(), "order.cancelled", UUID.randomUUID(), "customer-1",
                List.of(), null, "EUR", Instant.now());
        assertThatExceptionOfType(AmqpRejectAndDontRequeueException.class)
                .isThrownBy(() -> consumer.onOrderCreated(wrongType));
    }

    private static CreateOrderRequest request(String sku, int quantity) {
        return new CreateOrderRequest("consumer-customer",
                List.of(new OrderLineRequest(sku, quantity)));
    }
}
