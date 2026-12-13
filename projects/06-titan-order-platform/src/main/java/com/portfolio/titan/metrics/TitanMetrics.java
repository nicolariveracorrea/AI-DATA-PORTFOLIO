package com.portfolio.titan.metrics;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

@Component
public class TitanMetrics {

    private final Counter ordersCreated;
    private final Counter idempotentReplays;
    private final Counter reservationsRejected;
    private final Counter eventsPublished;
    private final Counter eventsFailed;
    private final Counter ordersConfirmed;
    private final Counter eventsDeduplicated;

    public TitanMetrics(MeterRegistry registry) {
        this.ordersCreated = Counter.builder("titan.orders.created")
                .description("Orders successfully created").register(registry);
        this.idempotentReplays = Counter.builder("titan.orders.idempotent_replays")
                .description("Create requests answered from an existing idempotent order").register(registry);
        this.reservationsRejected = Counter.builder("titan.stock.reservations_rejected")
                .description("Order requests rejected because stock was insufficient").register(registry);
        this.eventsPublished = Counter.builder("titan.events.published")
                .description("Outbox events published to RabbitMQ").register(registry);
        this.eventsFailed = Counter.builder("titan.events.failed")
                .description("Outbox publication attempts that failed").register(registry);
        this.ordersConfirmed = Counter.builder("titan.orders.confirmed")
                .description("Orders confirmed by the order.created consumer").register(registry);
        this.eventsDeduplicated = Counter.builder("titan.events.deduplicated")
                .description("Duplicate consumer deliveries ignored").register(registry);
    }

    public void orderCreated() {
        ordersCreated.increment();
    }

    public void idempotentReplay() {
        idempotentReplays.increment();
    }

    public void reservationRejected() {
        reservationsRejected.increment();
    }

    public void eventPublished() {
        eventsPublished.increment();
    }

    public void eventFailed() {
        eventsFailed.increment();
    }

    public void orderConfirmed() {
        ordersConfirmed.increment();
    }

    public void eventDeduplicated() {
        eventsDeduplicated.increment();
    }
}
