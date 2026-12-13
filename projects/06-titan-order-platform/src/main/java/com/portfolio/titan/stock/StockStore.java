package com.portfolio.titan.stock;

import java.util.List;
import java.util.Map;

/**
 * Fast, atomic stock gate. The production implementation is Redis-backed;
 * tests use an in-memory implementation with the same all-or-nothing semantics.
 */
public interface StockStore {

    ReservationResult reserve(List<StockReservation> reservations);

    void release(List<StockReservation> reservations);

    StockAdjustmentResult adjust(String sku, int delta);

    long available(String sku);

    void reconcile(Map<String, Integer> stockBySku);

    void putIfAbsent(String sku, int available);
}
