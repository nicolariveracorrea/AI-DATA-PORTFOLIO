package com.portfolio.titan.support;

import com.portfolio.titan.stock.ReservationResult;
import com.portfolio.titan.stock.StockAdjustmentResult;
import com.portfolio.titan.stock.StockReservation;
import com.portfolio.titan.stock.StockStore;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Test double with the same all-or-nothing semantics as the Redis Lua script,
 * implemented with a single lock so concurrency tests are deterministic.
 */
public class InMemoryStockStore implements StockStore {

    private final Map<String, Long> stock = new HashMap<>();
    private final ReentrantLock lock = new ReentrantLock();

    @Override
    public ReservationResult reserve(List<StockReservation> reservations) {
        lock.lock();
        try {
            for (StockReservation reservation : reservations) {
                long available = stock.getOrDefault(reservation.sku(), 0L);
                if (available < reservation.quantity()) {
                    return ReservationResult.insufficient(reservation.sku(), available);
                }
            }
            for (StockReservation reservation : reservations) {
                stock.computeIfPresent(reservation.sku(),
                        (sku, available) -> available - reservation.quantity());
            }
            return ReservationResult.success();
        } finally {
            lock.unlock();
        }
    }

    @Override
    public void release(List<StockReservation> reservations) {
        lock.lock();
        try {
            for (StockReservation reservation : reservations) {
                stock.merge(reservation.sku(), (long) reservation.quantity(), Long::sum);
            }
        } finally {
            lock.unlock();
        }
    }

    @Override
    public StockAdjustmentResult adjust(String sku, int delta) {
        lock.lock();
        try {
            Long current = stock.get(sku);
            if (current == null) {
                return StockAdjustmentResult.missingCounter();
            }
            long updated = current + delta;
            if (updated < 0) {
                return StockAdjustmentResult.rejected(current);
            }
            stock.put(sku, updated);
            return StockAdjustmentResult.applied(updated);
        } finally {
            lock.unlock();
        }
    }

    @Override
    public long available(String sku) {
        lock.lock();
        try {
            return stock.getOrDefault(sku, -1L);
        } finally {
            lock.unlock();
        }
    }

    @Override
    public void reconcile(Map<String, Integer> stockBySku) {
        lock.lock();
        try {
            stock.clear();
            stockBySku.forEach((sku, quantity) -> stock.put(sku, (long) quantity));
        } finally {
            lock.unlock();
        }
    }

    @Override
    public void putIfAbsent(String sku, int available) {
        lock.lock();
        try {
            stock.putIfAbsent(sku, (long) available);
        } finally {
            lock.unlock();
        }
    }

    public void put(String sku, int available) {
        lock.lock();
        try {
            stock.put(sku, (long) available);
        } finally {
            lock.unlock();
        }
    }

    public void clear() {
        lock.lock();
        try {
            stock.clear();
        } finally {
            lock.unlock();
        }
    }
}
