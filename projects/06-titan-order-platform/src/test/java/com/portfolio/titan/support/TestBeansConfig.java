package com.portfolio.titan.support;

import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;

@TestConfiguration(proxyBeanMethods = false)
public class TestBeansConfig {

    @Bean
    public InMemoryStockStore inMemoryStockStore() {
        return new InMemoryStockStore();
    }

    @Bean
    public RecordingEventPublisher recordingEventPublisher() {
        return new RecordingEventPublisher();
    }
}
