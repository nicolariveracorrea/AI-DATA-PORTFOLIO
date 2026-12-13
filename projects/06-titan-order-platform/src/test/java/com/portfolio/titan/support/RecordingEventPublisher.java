package com.portfolio.titan.support;

import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.service.EventPublisher;

import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

public class RecordingEventPublisher implements EventPublisher {

    private final List<OrderCreatedEvent> events = new CopyOnWriteArrayList<>();
    private volatile boolean failing;

    @Override
    public void publish(OrderCreatedEvent event) {
        if (failing) {
            throw new IllegalStateException("Simulated broker outage");
        }
        events.add(event);
    }

    public List<OrderCreatedEvent> events() {
        return List.copyOf(events);
    }

    public void reset() {
        events.clear();
        failing = false;
    }

    public void fail(boolean value) {
        this.failing = value;
    }
}
