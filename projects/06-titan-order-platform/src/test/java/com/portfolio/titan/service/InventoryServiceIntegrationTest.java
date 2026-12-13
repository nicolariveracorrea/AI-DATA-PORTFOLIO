package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.InventoryItemResponse;
import com.portfolio.titan.support.AbstractIntegrationTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatExceptionOfType;

class InventoryServiceIntegrationTest extends AbstractIntegrationTest {

    @org.springframework.beans.factory.annotation.Autowired
    private InventoryService inventoryService;

    @Test
    void listsInventorySortedBySku() {
        List<InventoryItemResponse> inventory = inventoryService.listInventory();

        assertThat(inventory).hasSize(8);
        assertThat(inventory).extracting(InventoryItemResponse::sku).isSorted();
        assertThat(inventory).anySatisfy(item -> {
            assertThat(item.sku()).isEqualTo(MOUSE);
            assertThat(item.availableStock()).isEqualTo(200);
        });
    }

    @Test
    void positiveAdjustmentUpdatesRedisAndPostgres() {
        InventoryItemResponse updated = inventoryService.adjustStock(MOUSE, 5);

        assertThat(updated.availableStock()).isEqualTo(205);
        assertThat(stockStore.available(MOUSE)).isEqualTo(205);
        assertThat(databaseStock(MOUSE)).isEqualTo(205);
    }

    @Test
    void negativeAdjustmentBelowZeroIsRejectedWithoutChangingAnything() {
        assertThatExceptionOfType(InsufficientStockException.class)
                .isThrownBy(() -> inventoryService.adjustStock(MOUSE, -201))
                .satisfies(ex -> {
                    assertThat(ex.getSku()).isEqualTo(MOUSE);
                    assertThat(ex.getAvailable()).isEqualTo(200);
                });

        assertThat(stockStore.available(MOUSE)).isEqualTo(200);
        assertThat(databaseStock(MOUSE)).isEqualTo(200);
    }

    @Test
    void zeroAdjustmentIsRejected() {
        assertThatExceptionOfType(InvalidStockAdjustmentException.class)
                .isThrownBy(() -> inventoryService.adjustStock(MOUSE, 0));
        assertThat(databaseStock(MOUSE)).isEqualTo(200);
    }

    @Test
    void unknownSkuIsRejected() {
        assertThatExceptionOfType(InventoryItemNotFoundException.class)
                .isThrownBy(() -> inventoryService.adjustStock("TITAN-NOPE", 1));
    }

    @Test
    @Timeout(60)
    void concurrentAdjustmentsAreNotLost() throws Exception {
        int increments = 12;
        ExecutorService executor = Executors.newFixedThreadPool(increments);
        CountDownLatch ready = new CountDownLatch(increments);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<InventoryItemResponse>> futures = new ArrayList<>(increments);

        try {
            for (int i = 0; i < increments; i++) {
                futures.add(executor.submit(() -> {
                    ready.countDown();
                    if (!start.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Start latch timed out");
                    }
                    return inventoryService.adjustStock(MOUSE, 1);
                }));
            }
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            for (Future<InventoryItemResponse> future : futures) {
                future.get(30, TimeUnit.SECONDS);
            }
        } finally {
            executor.shutdownNow();
        }

        assertThat(stockStore.available(MOUSE)).isEqualTo(212);
        assertThat(databaseStock(MOUSE)).isEqualTo(212);
    }
}
