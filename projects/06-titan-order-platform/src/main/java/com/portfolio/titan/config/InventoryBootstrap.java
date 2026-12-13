package com.portfolio.titan.config;

import com.portfolio.titan.domain.InventoryItemEntity;
import com.portfolio.titan.domain.InventoryRepository;
import com.portfolio.titan.stock.StockStore;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.stream.Collectors;

/**
 * Postgres is the durable source of truth. On startup the Redis sellable
 * counters are rebuilt from it. This also repairs the small window where a
 * process died after reserving in Redis but before committing the order.
 */
@Component
@Profile("!test")
public class InventoryBootstrap implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(InventoryBootstrap.class);

    private final InventoryRepository inventoryRepository;
    private final StockStore stockStore;
    private final boolean reconcileOnStartup;

    public InventoryBootstrap(InventoryRepository inventoryRepository,
                              StockStore stockStore,
                              @Value("${titan.inventory.reconcile-on-startup:true}") boolean reconcileOnStartup) {
        this.inventoryRepository = inventoryRepository;
        this.stockStore = stockStore;
        this.reconcileOnStartup = reconcileOnStartup;
    }

    @Override
    public void run(ApplicationArguments args) {
        Map<String, Integer> stock = inventoryRepository.findAllByOrderBySkuAsc().stream()
                .collect(Collectors.toMap(InventoryItemEntity::getSku, InventoryItemEntity::getAvailableStock));
        if (reconcileOnStartup) {
            stockStore.reconcile(stock);
            log.info("Inventory counters reconciled from PostgreSQL ({} SKUs)", stock.size());
        } else {
            stock.forEach(stockStore::putIfAbsent);
            log.info("Inventory counters seeded only when absent ({} SKUs)", stock.size());
        }
    }
}
