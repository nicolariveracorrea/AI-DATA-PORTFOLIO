package com.portfolio.titan.stock;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.data.redis.connection.RedisStandaloneConfiguration;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.DockerImageName;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Optional integration test against a real Redis container. It is an IT, so it
 * is not part of {@code mvn test}; run it with {@code mvn verify} (Docker needed).
 */
@Testcontainers(disabledWithoutDocker = true)
class RedisStockStoreIT {

    @Container
    static final GenericContainer<?> REDIS = new GenericContainer<>(DockerImageName.parse("redis:7.4-alpine"))
            .withExposedPorts(6379);

    private LettuceConnectionFactory connectionFactory;
    private RedisStockStore stockStore;

    @BeforeEach
    void setUp() {
        RedisStandaloneConfiguration configuration =
                new RedisStandaloneConfiguration(REDIS.getHost(), REDIS.getMappedPort(6379));
        connectionFactory = new LettuceConnectionFactory(configuration);
        connectionFactory.afterPropertiesSet();
        connectionFactory.start();
        StringRedisTemplate template = new StringRedisTemplate(connectionFactory);
        template.afterPropertiesSet();
        stockStore = new RedisStockStore(template, "it:stock:" + UUID.randomUUID() + ":");
    }

    @AfterEach
    void tearDown() {
        if (connectionFactory != null) {
            connectionFactory.destroy();
        }
    }

    @Test
    void reserveIsAllOrNothingAcrossSkus() {
        stockStore.reconcile(Map.of("SKU-A", 3, "SKU-B", 1));

        ReservationResult result = stockStore.reserve(List.of(
                new StockReservation("SKU-A", 2),
                new StockReservation("SKU-B", 2)));

        assertThat(result.reserved()).isFalse();
        assertThat(result.failingSku()).isEqualTo("SKU-B");
        assertThat(result.availableAtFailure()).isEqualTo(1);
        assertThat(stockStore.available("SKU-A")).isEqualTo(3);
        assertThat(stockStore.available("SKU-B")).isEqualTo(1);
    }

    @Test
    void reserveAndReleaseAdjustTheCounter() {
        stockStore.reconcile(Map.of("SKU-A", 5));

        assertThat(stockStore.reserve(List.of(new StockReservation("SKU-A", 4))).reserved()).isTrue();
        assertThat(stockStore.available("SKU-A")).isEqualTo(1);

        stockStore.release(List.of(new StockReservation("SKU-A", 4)));
        assertThat(stockStore.available("SKU-A")).isEqualTo(5);
    }

    @Test
    void adjustRejectsNegativeResultAtomically() {
        stockStore.reconcile(Map.of("SKU-A", 2));

        StockAdjustmentResult rejected = stockStore.adjust("SKU-A", -3);
        assertThat(rejected.applied()).isFalse();
        assertThat(rejected.available()).isEqualTo(2);
        assertThat(stockStore.available("SKU-A")).isEqualTo(2);

        StockAdjustmentResult applied = stockStore.adjust("SKU-A", -2);
        assertThat(applied.applied()).isTrue();
        assertThat(applied.available()).isZero();
        assertThat(stockStore.available("SKU-A")).isZero();
    }

    @Test
    void missingCounterIsReported() {
        assertThat(stockStore.adjust("SKU-MISSING", 1).missing()).isTrue();
        assertThat(stockStore.available("SKU-MISSING")).isEqualTo(-1);
    }

    @Test
    @Timeout(60)
    void concurrentReservationsNeverGoNegative() throws Exception {
        int initialStock = 10;
        int attempts = 25;
        stockStore.reconcile(Map.of("SKU-A", initialStock));

        ExecutorService executor = Executors.newFixedThreadPool(attempts);
        CountDownLatch ready = new CountDownLatch(attempts);
        CountDownLatch start = new CountDownLatch(1);
        AtomicInteger successes = new AtomicInteger();
        List<Future<?>> futures = new ArrayList<>(attempts);

        try {
            for (int i = 0; i < attempts; i++) {
                futures.add(executor.submit(() -> {
                    ready.countDown();
                    if (!start.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Start latch timed out");
                    }
                    if (stockStore.reserve(List.of(new StockReservation("SKU-A", 1))).reserved()) {
                        successes.incrementAndGet();
                    }
                    return null;
                }));
            }
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            for (Future<?> future : futures) {
                future.get(30, TimeUnit.SECONDS);
            }
        } finally {
            executor.shutdownNow();
        }

        assertThat(successes.get()).isEqualTo(initialStock);
        assertThat(stockStore.available("SKU-A")).isZero();
    }
}
