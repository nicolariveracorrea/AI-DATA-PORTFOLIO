package com.portfolio.titan.messaging;

import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.config.RabbitConfig;
import com.portfolio.titan.service.EventPublisher;
import org.springframework.amqp.core.MessageProperties;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Publishes with publisher confirms and mandatory routing. The outbox marks an
 * event as PUBLISHED only after the broker acknowledges it, which closes the
 * "TCP send succeeded but the broker never persisted the message" gap.
 */
@Component
@Profile("!test")
public class RabbitOrderEventPublisher implements EventPublisher {

    private static final long CONFIRM_TIMEOUT_SECONDS = 5L;

    private final RabbitTemplate rabbitTemplate;

    public RabbitOrderEventPublisher(RabbitTemplate rabbitTemplate) {
        this.rabbitTemplate = rabbitTemplate;
    }

    @Override
    public void publish(OrderCreatedEvent event) {
        CorrelationData correlation = new CorrelationData(event.eventId().toString());
        rabbitTemplate.convertAndSend(
                RabbitConfig.ORDERS_EXCHANGE,
                RabbitConfig.ORDER_CREATED_ROUTING_KEY,
                event,
                message -> {
                    message.getMessageProperties().setMessageId(event.eventId().toString());
                    message.getMessageProperties().setContentType(MessageProperties.CONTENT_TYPE_JSON);
                    return message;
                },
                correlation);

        try {
            CorrelationData.Confirm confirm = correlation.getFuture().get(CONFIRM_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (confirm == null || !confirm.isAck()) {
                throw new IllegalStateException("Broker rejected order.created event " + event.eventId());
            }
            if (correlation.getReturned() != null) {
                throw new IllegalStateException("order.created event " + event.eventId() + " was unroutable");
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("Interrupted while waiting for publisher confirm", ex);
        } catch (ExecutionException | TimeoutException ex) {
            throw new IllegalStateException("No publisher confirm for order.created event " + event.eventId(), ex);
        }
    }
}
