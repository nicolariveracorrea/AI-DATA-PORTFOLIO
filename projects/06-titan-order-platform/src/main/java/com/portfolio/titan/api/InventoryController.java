package com.portfolio.titan.api;

import com.portfolio.titan.api.dto.AdjustStockRequest;
import com.portfolio.titan.api.dto.InventoryItemResponse;
import com.portfolio.titan.service.InventoryService;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/v1/inventory")
public class InventoryController {

    private final InventoryService inventoryService;

    public InventoryController(InventoryService inventoryService) {
        this.inventoryService = inventoryService;
    }

    @GetMapping
    public List<InventoryItemResponse> listInventory() {
        return inventoryService.listInventory();
    }

    @PostMapping("/{sku}/adjustments")
    public InventoryItemResponse adjustStock(@PathVariable String sku,
                                             @Valid @RequestBody AdjustStockRequest request) {
        return inventoryService.adjustStock(sku, request.delta());
    }
}
