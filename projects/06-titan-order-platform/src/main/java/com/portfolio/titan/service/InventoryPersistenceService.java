package com.portfolio.titan.service;

import com.portfolio.titan.api.dto.InventoryItemResponse;
import com.portfolio.titan.domain.InventoryItemEntity;
import com.portfolio.titan.domain.InventoryRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Clock;

@Service
public class InventoryPersistenceService {

    private final InventoryRepository inventoryRepository;
    private final Clock clock;

    public InventoryPersistenceService(InventoryRepository inventoryRepository, Clock clock) {
        this.inventoryRepository = inventoryRepository;
        this.clock = clock;
    }

    @Transactional
    public InventoryItemResponse applyDelta(String sku, int delta) {
        InventoryItemEntity item = inventoryRepository.findForUpdate(sku)
                .orElseThrow(() -> new InventoryItemNotFoundException(sku));
        int updated = item.getAvailableStock() + delta;
        if (updated < 0) {
            throw new InsufficientStockException(sku, -delta, item.getAvailableStock());
        }
        item.setAvailableStock(updated, clock.instant());
        return InventoryItemResponse.from(item);
    }
}
