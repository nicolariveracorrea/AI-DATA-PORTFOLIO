package com.portfolio.titan.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.domain.OutboxEventEntity;
import com.portfolio.titan.domain.OutboxEventRepository;
import com.portfolio.titan.metrics.TitanMetrics;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * Transactional-outbox dispatcher: publishes {@code order.created} events at
 * least once. Failures are retried with exponential backoff; a message that was
 * already published can be duplicated, which the consumer tolerates.
 */
@Component
public class OutboxDispatcher {

    private static final Logger log = LoggerFactory.getLogger(OutboxDispatcher.class);

    private final OutboxEventRepository outboxEventRepository;
    private final EventPublisher eventPublisher;
    private final ObjectMapper objectMapper;
    private final TitanMetrics metrics;
    private final Clock clock;
    private final int batchSize;
    private final int maxAttempts;

    public OutboxDispatcher(OutboxEventRepository outboxEventRepository,
                            EventPublisher eventPublisher,
                            ObjectMapper objectMapper,
                            TitanMetrics metrics,
                            Clock clock,
                            @Value("${titan.outbox.batch-size:50}") int batchSize,
                            @Value("${titan.outbox.max-attempts:10}") int maxAttempts) {
        this.outboxEventRepository = outboxEventRepository;
        this.eventPublisher = eventPublisher;
        this.objectMapper = objectMapper;
        this.metrics = metrics;
        this.clock = clock;
        this.batchSize = batchSize;
        this.maxAttempts = maxAttempts;
    }

    @Scheduled(fixedDelayString = "${titan.outbox.poll-interval-ms:2000}",
            initialDelayString = "${titan.outbox.initial-delay-ms:3000}")
    public void dispatchPending() {
        List<UUID> due = outboxEventRepository.findDueIds(clock.instant(), PageRequest.of(0, batchSize));
        for (UUID eventId : due) {
            dispatch(eventId);
        }
    }

    public boolean dispatch(UUID eventId) {
        if (outboxEventRepository.claim(eventId) == 0) {
            return false;
        }
        OutboxEventEntity event = outboxEventRepository.findById(eventId).orElse(null);
        if (event == null) {
            return false;
        }
        try {
            OrderCreatedEvent payload = objectMapper.readValue(event.getPayload(), OrderCreatedEvent.class);
            eventPublisher.publish(payload);
            outboxEventRepository.markPublished(eventId, clock.instant());
            metrics.eventPublished();
            log.info("Published {} event {} for order {}", event.getEventType(), eventId, event.getAggregateId());
            return true;
        } catch (Exception ex) {
            metrics.eventFailed();
            int attempts = event.getAttempts() + 1;
            String error = truncate(ex.getClass().getSimpleName() + ": " + String.valueOf(ex.getMessage()), 500);
            if (attempts >= maxAttempts) {
                outboxEventRepository.markFailed(eventId, attempts, error);
                log.error("Giving up on outbox event {} after {} attempts", eventId, attempts, ex);
            } else {
                Instant nextAttemptAt = clock.instant().plusSeconds(backoffSeconds(attempts));
                outboxEventRepository.reschedule(eventId, attempts, nextAttemptAt, error);
                log.warn("Outbox event {} failed (attempt {}); retrying after {}", eventId, attempts, nextAttemptAt, ex);
            }
            return false;
        }
    }

    private long backoffSeconds(int attempts) {
        return Math.min(60L, 1L << Math.min(attempts, 6));
    }

    private static String truncate(String value, int max) {
        return value.length() <= max ? value : value.substring(0, max);
    }
}
