package com.portfolio.titan.config;

import com.portfolio.titan.domain.OutboxEventRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

/**
 * A process that crashed after claiming an outbox row would leave it in
 * SENDING. Reset those rows so the scheduler can retry them (at-least-once).
 */
@Component
@Profile("!test")
public class OutboxStartupRecovery implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(OutboxStartupRecovery.class);

    private final OutboxEventRepository outboxEventRepository;

    public OutboxStartupRecovery(OutboxEventRepository outboxEventRepository) {
        this.outboxEventRepository = outboxEventRepository;
    }

    @Override
    public void run(ApplicationArguments args) {
        int reset = outboxEventRepository.resetInFlight();
        if (reset > 0) {
            log.warn("Reset {} outbox events stuck in SENDING back to PENDING", reset);
        }
    }
}
