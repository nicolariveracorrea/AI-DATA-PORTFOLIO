package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.OrderCreatedEvent;

/**
 * Port used by the outbox dispatcher. Production publishes to RabbitMQ; tests
 * use a recording fake.
 */
public interface EventPublisher {

    void publish(OrderCreatedEvent event);
}
