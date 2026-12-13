package com.portfolio.titan.stock;

public record ReservationResult(boolean reserved, String failingSku, long availableAtFailure) {

    public static ReservationResult success() {
        return new ReservationResult(true, null, -1);
    }

    public static ReservationResult insufficient(String sku, long available) {
        return new ReservationResult(false, sku, available);
    }
}
