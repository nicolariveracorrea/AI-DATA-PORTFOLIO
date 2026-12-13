package com.portfolio.titan.support;

import org.junit.jupiter.api.BeforeEach;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import java.util.LinkedHashMap;
import java.util.Map;

@SpringBootTest
@ActiveProfiles("test")
@Import(TestBeansConfig.class)
public abstract class AbstractIntegrationTest {

    protected static final String MOUSE = "TITAN-MOUSE";
    protected static final String KEYBOARD = "TITAN-KEYBOARD";
    protected static final String HEADSET = "TITAN-HEADSET";

    private static final Map<String, Integer> INITIAL_STOCK = initialStock();

    @Autowired
    protected JdbcTemplate jdbcTemplate;

    @Autowired
    protected InMemoryStockStore stockStore;

    @Autowired
    protected RecordingEventPublisher eventPublisher;

    @BeforeEach
    void resetState() {
        jdbcTemplate.update("DELETE FROM notification");
        jdbcTemplate.update("DELETE FROM processed_event");
        jdbcTemplate.update("DELETE FROM outbox_event");
        jdbcTemplate.update("DELETE FROM order_lines");
        jdbcTemplate.update("DELETE FROM orders");

        stockStore.clear();
        INITIAL_STOCK.forEach((sku, quantity) -> {
            jdbcTemplate.update("UPDATE inventory SET available_stock = ?, version = 0 WHERE sku = ?",
                    quantity, sku);
            stockStore.put(sku, quantity);
        });
        eventPublisher.reset();
    }

    /**
     * Keeps Postgres and the fake Redis counter aligned for a SKU.
     */
    protected void setStock(String sku, int quantity) {
        int updated = jdbcTemplate.update("UPDATE inventory SET available_stock = ?, version = 0 WHERE sku = ?",
                quantity, sku);
        if (updated != 1) {
            throw new IllegalStateException("Unknown test SKU " + sku);
        }
        stockStore.put(sku, quantity);
    }

    protected int databaseStock(String sku) {
        Integer value = jdbcTemplate.queryForObject(
                "SELECT available_stock FROM inventory WHERE sku = ?", Integer.class, sku);
        return value == null ? -1 : value;
    }

    private static Map<String, Integer> initialStock() {
        Map<String, Integer> stock = new LinkedHashMap<>();
        stock.put("TITAN-KEYBOARD", 120);
        stock.put("TITAN-MOUSE", 200);
        stock.put("TITAN-MONITOR-27", 40);
        stock.put("TITAN-DOCK-USB", 75);
        stock.put("TITAN-HEADSET", 60);
        stock.put("TITAN-WEBCAM", 30);
        stock.put("TITAN-SSD-1TB", 150);
        stock.put("TITAN-HUB-7", 90);
        return Map.copyOf(stock);
    }
}
