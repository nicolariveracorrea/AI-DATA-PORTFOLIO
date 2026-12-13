package com.portfolio.titan.service;

import java.util.List;

public class DuplicateSkuException extends RuntimeException {

    private final List<String> skus;

    public DuplicateSkuException(List<String> skus) {
        super("An order cannot contain the same SKU more than once: " + String.join(", ", skus));
        this.skus = List.copyOf(skus);
    }

    public List<String> getSkus() {
        return skus;
    }
}
