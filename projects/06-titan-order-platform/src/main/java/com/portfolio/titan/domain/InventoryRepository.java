package com.portfolio.titan.domain;

import jakarta.persistence.LockModeType;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

public interface InventoryRepository extends JpaRepository<InventoryItemEntity, String> {

    List<InventoryItemEntity> findAllByOrderBySkuAsc();

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from InventoryItemEntity i where i.sku in :skus order by i.sku asc")
    List<InventoryItemEntity> findAllForUpdate(@Param("skus") Collection<String> skus);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from InventoryItemEntity i where i.sku = :sku")
    Optional<InventoryItemEntity> findForUpdate(@Param("sku") String sku);
}
