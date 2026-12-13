package com.portfolio.titan.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.Version;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Objects;

@Entity
@Table(name = "inventory")
public class InventoryItemEntity {

    @Id
    @Column(length = 50)
    private String sku;

    @Column(nullable = false, length = 120)
    private String name;

    @Column(nullable = false, length = 60)
    private String category;

    @Column(name = "unit_price", nullable = false, precision = 12, scale = 2)
    private BigDecimal unitPrice;

    @Column(name = "available_stock", nullable = false)
    private int availableStock;

    @Version
    @Column(nullable = false)
    private Long version;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    protected InventoryItemEntity() {
        // JPA
    }

    public InventoryItemEntity(String sku, String name, String category, BigDecimal unitPrice,
                               int availableStock, Instant updatedAt) {
        this.sku = Objects.requireNonNull(sku);
        this.name = Objects.requireNonNull(name);
        this.category = Objects.requireNonNull(category);
        this.unitPrice = Objects.requireNonNull(unitPrice);
        this.availableStock = availableStock;
        this.updatedAt = Objects.requireNonNull(updatedAt);
    }

    public void setAvailableStock(int availableStock, Instant now) {
        if (availableStock < 0) {
            throw new IllegalArgumentException("availableStock must not be negative");
        }
        this.availableStock = availableStock;
        this.updatedAt = now;
    }

    public String getSku() {
        return sku;
    }

    public String getName() {
        return name;
    }

    public String getCategory() {
        return category;
    }

    public BigDecimal getUnitPrice() {
        return unitPrice;
    }

    public int getAvailableStock() {
        return availableStock;
    }

    public Instant getUpdatedAt() {
        return updatedAt;
    }
}
