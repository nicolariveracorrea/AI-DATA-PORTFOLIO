package com.portfolio.titan.stock;

/**
 * Outcome of adjusting the sellable stock of one SKU.
 *
 * @param applied  true when the adjustment was applied atomically
 * @param missing  true when the SKU has no live counter in Redis
 * @param available the resulting value when applied, or the current value when rejected
 */
public record StockAdjustmentResult(boolean applied, boolean missing, long available) {

    public static StockAdjustmentResult applied(long available) {
        return new StockAdjustmentResult(true, false, available);
    }

    public static StockAdjustmentResult rejected(long available) {
        return new StockAdjustmentResult(false, false, available);
    }

    public static StockAdjustmentResult missingCounter() {
        return new StockAdjustmentResult(false, true, -1);
    }
}
