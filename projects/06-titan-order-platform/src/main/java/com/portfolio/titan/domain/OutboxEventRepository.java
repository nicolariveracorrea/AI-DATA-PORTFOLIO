package com.portfolio.titan.domain;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

public interface OutboxEventRepository extends JpaRepository<OutboxEventEntity, UUID> {

    @Query("""
            select e.id from OutboxEventEntity e
            where e.status = com.portfolio.titan.domain.OutboxStatus.PENDING
              and e.nextAttemptAt <= :now
            order by e.createdAt asc
            """)
    List<UUID> findDueIds(@Param("now") Instant now, Pageable pageable);

    @Transactional
    @Modifying
    @Query(value = "update outbox_event set status = 'SENDING' where id = :id and status = 'PENDING'",
            nativeQuery = true)
    int claim(@Param("id") UUID id);

    @Transactional
    @Modifying
    @Query(value = "update outbox_event set status = 'PUBLISHED', published_at = :now, last_error = null "
            + "where id = :id", nativeQuery = true)
    int markPublished(@Param("id") UUID id, @Param("now") Instant now);

    @Transactional
    @Modifying
    @Query(value = "update outbox_event set status = 'PENDING', attempts = :attempts, "
            + "next_attempt_at = :nextAttemptAt, last_error = :error where id = :id", nativeQuery = true)
    int reschedule(@Param("id") UUID id,
                   @Param("attempts") int attempts,
                   @Param("nextAttemptAt") Instant nextAttemptAt,
                   @Param("error") String error);

    @Transactional
    @Modifying
    @Query(value = "update outbox_event set status = 'FAILED', attempts = :attempts, last_error = :error "
            + "where id = :id", nativeQuery = true)
    int markFailed(@Param("id") UUID id, @Param("attempts") int attempts, @Param("error") String error);

    @Transactional
    @Modifying
    @Query(value = "update outbox_event set status = 'PENDING' where status = 'SENDING'", nativeQuery = true)
    int resetInFlight();

    long countByStatus(OutboxStatus status);
}
