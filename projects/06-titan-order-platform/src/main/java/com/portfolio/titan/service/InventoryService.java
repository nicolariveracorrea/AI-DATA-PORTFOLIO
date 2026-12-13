package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.InventoryItemResponse;
import com.portfolio.titan.domain.InventoryItemEntity;
import com.portfolio.titan.domain.InventoryRepository;
import com.portfolio.titan.stock.StockAdjustmentResult;
import com.portfolio.titan.stock.StockStore;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class InventoryService {

    private static final Logger log = LoggerFactory.getLogger(InventoryService.class);

    private final InventoryRepository inventoryRepository;
    private final InventoryPersistenceService inventoryPersistenceService;
    private final StockStore stockStore;

    public InventoryService(InventoryRepository inventoryRepository,
                            InventoryPersistenceService inventoryPersistenceService,
                            StockStore stockStore) {
        this.inventoryRepository = inventoryRepository;
        this.inventoryPersistenceService = inventoryPersistenceService;
        this.stockStore = stockStore;
    }

    @Transactional(readOnly = true)
    public List<InventoryItemResponse> listInventory() {
        return inventoryRepository.findAllByOrderBySkuAsc().stream()
                .map(InventoryItemResponse::from)
                .toList();
    }

    @Transactional(readOnly = true)
    public List<InventoryItemEntity> requireAll(List<String> skus) {
        List<InventoryItemEntity> items = inventoryRepository.findAllById(skus);
        if (items.size() != skus.size()) {
            List<String> found = items.stream().map(InventoryItemEntity::getSku).toList();
            String missing = skus.stream().filter(sku -> !found.contains(sku)).findFirst().orElse("unknown");
            throw new InventoryItemNotFoundException(missing);
        }
        return items;
    }

    public InventoryItemResponse adjustStock(String sku, int delta) {
        if (delta == 0) {
            throw new InvalidStockAdjustmentException("delta must not be zero");
        }

        InventoryItemEntity item = inventoryRepository.findById(sku)
                .orElseThrow(() -> new InventoryItemNotFoundException(sku));

        StockAdjustmentResult adjustment = stockStore.adjust(sku, delta);
        if (adjustment.missing()) {
            // Redis keys are rebuilt on startup, but an item added while the app
            // is running may not have a counter yet. Seed it from Postgres once.
            stockStore.putIfAbsent(sku, item.getAvailableStock());
            adjustment = stockStore.adjust(sku, delta);
        }
        if (adjustment.missing()) {
            throw new IllegalStateException("Stock counter for " + sku + " could not be initialized in Redis");
        }
        if (!adjustment.applied()) {
            throw new InsufficientStockException(sku, -delta, adjustment.available());
        }

        try {
            return inventoryPersistenceService.applyDelta(sku, delta);
        } catch (RuntimeException ex) {
            try {
                stockStore.adjust(sku, -delta);
            } catch (RuntimeException compensationFailure) {
                log.error("Could not compensate Redis adjustment for SKU {}; startup reconciliation will repair it",
                        sku, compensationFailure);
            }
            throw ex;
        }
    }
}
