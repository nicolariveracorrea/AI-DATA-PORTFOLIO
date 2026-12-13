package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.OrderCreatedEvent;
import com.portfolio.titan.config.RabbitConfig;
import com.portfolio.titan.domain.ProcessedEventRepository;
import com.portfolio.titan.metrics.TitanMetrics;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Component;

@Component
public class OrderCreatedConsumer {

    private static final Logger log = LoggerFactory.getLogger(OrderCreatedConsumer.class);

    private final OrderProcessingService processingService;
    private final ProcessedEventRepository processedEventRepository;
    private final TitanMetrics metrics;

    public OrderCreatedConsumer(OrderProcessingService processingService,
                                ProcessedEventRepository processedEventRepository,
                                TitanMetrics metrics) {
        this.processingService = processingService;
        this.processedEventRepository = processedEventRepository;
        this.metrics = metrics;
    }

    @RabbitListener(queues = RabbitConfig.ORDER_CREATED_QUEUE)
    public void onOrderCreated(OrderCreatedEvent event) {
        if (event == null || event.eventId() == null || event.orderId() == null) {
            throw new AmqpRejectAndDontRequeueException("Malformed order.created event");
        }
        if (!OrderCreatedEvent.TYPE.equals(event.eventType())) {
            throw new AmqpRejectAndDontRequeueException("Unexpected event type: " + event.eventType());
        }

        try {
            processingService.process(event);
        } catch (UnknownOrderEventException ex) {
            // Poison message: retrying cannot fix a missing order.
            throw new AmqpRejectAndDontRequeueException(
                    "Order %s referenced by event %s does not exist".formatted(event.orderId(), event.eventId()), ex);
        } catch (DataIntegrityViolationException ex) {
            // Two deliveries of the same event raced on processed_event.
            if (!processedEventRepository.existsById(event.eventId())) {
                throw ex;
            }
            metrics.eventDeduplicated();
            log.info("Concurrent duplicate delivery of event {} ignored", event.eventId());
        }
    }
}
