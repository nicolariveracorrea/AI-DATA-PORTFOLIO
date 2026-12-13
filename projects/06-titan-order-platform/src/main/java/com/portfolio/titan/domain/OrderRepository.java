package com.portfolio.titan.domain;

import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;
import java.util.UUID;

public interface OrderRepository extends JpaRepository<OrderEntity, UUID> {

    @Override
    @EntityGraph(attributePaths = "lines")
    Optional<OrderEntity> findById(UUID id);

    @EntityGraph(attributePaths = "lines")
    Optional<OrderEntity> findByIdempotencyKey(String idempotencyKey);
}
