package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.domain.NotificationEntity;
import com.portfolio.titan.domain.NotificationRepository;
import com.portfolio.titan.domain.OrderEntity;
import com.portfolio.titan.domain.OrderRepository;
import com.portfolio.titan.domain.OrderStatus;
import com.portfolio.titan.domain.ProcessedEventEntity;
import com.portfolio.titan.domain.ProcessedEventRepository;
import com.portfolio.titan.metrics.TitanMetrics;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Clock;
import java.util.UUID;

/**
 * Idempotent state transition triggered by {@code order.created}.
 * The processed_event primary key and the order update/notification are
 * committed in the same database transaction.
 */
@Service
public class OrderProcessingService {

    private static final Logger log = LoggerFactory.getLogger(OrderProcessingService.class);
    public static final String CONSUMER_NAME = "order-created-consumer";

    private final OrderRepository orderRepository;
    private final ProcessedEventRepository processedEventRepository;
    private final NotificationRepository notificationRepository;
    private final TitanMetrics metrics;
    private final Clock clock;

    public OrderProcessingService(OrderRepository orderRepository,
                                  ProcessedEventRepository processedEventRepository,
                                  NotificationRepository notificationRepository,
                                  TitanMetrics metrics,
                                  Clock clock) {
        this.orderRepository = orderRepository;
        this.processedEventRepository = processedEventRepository;
        this.notificationRepository = notificationRepository;
        this.metrics = metrics;
        this.clock = clock;
    }

    @Transactional
    public void process(OrderCreatedEvent event) {
        if (processedEventRepository.existsById(event.eventId())) {
            metrics.eventDeduplicated();
            log.info("Event {} already processed; skipping", event.eventId());
            return;
        }

        OrderEntity order = orderRepository.findById(event.orderId())
                .orElseThrow(() -> new UnknownOrderEventException(event.orderId()));

        if (order.getStatus() == OrderStatus.PENDING) {
            order.confirm(clock.instant());
            notificationRepository.save(new NotificationEntity(
                    UUID.randomUUID(),
                    order.getId(),
                    "ORDER_CONFIRMED",
                    "Order %s confirmed for customer %s".formatted(order.getId(), order.getCustomerId()),
                    clock.instant()));
            metrics.orderConfirmed();
        }

        processedEventRepository.saveAndFlush(
                new ProcessedEventEntity(event.eventId(), CONSUMER_NAME, clock.instant()));
        log.info("Processed event {} for order {}; status is now {}",
                event.eventId(), order.getId(), order.getStatus());
    }
}
