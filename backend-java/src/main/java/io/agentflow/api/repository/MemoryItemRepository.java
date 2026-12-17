package io.agentflow.api.repository;

import io.agentflow.api.entity.MemoryItemEntity;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface MemoryItemRepository extends JpaRepository<MemoryItemEntity, String> {

    Optional<MemoryItemEntity> findByIdAndTenantId(String id, String tenantId);

    List<MemoryItemEntity> findByTenantIdAndKind(String tenantId, String kind);

    @Query(
            """
            SELECT m FROM MemoryItemEntity m
            WHERE m.tenantId = :tenantId
              AND (m.expiresAt IS NULL OR m.expiresAt > :now)
              AND (:scope IS NULL OR m.scope = :scope)
              AND (:kind IS NULL OR m.kind = :kind)
              AND (:threadId IS NULL OR m.threadId = :threadId)
              AND (:agentId IS NULL OR m.agentId = :agentId)
              AND (:projectId IS NULL OR m.projectId = :projectId)
            ORDER BY m.createdAt DESC
            """)
    List<MemoryItemEntity> findCandidates(
            @Param("tenantId") String tenantId,
            @Param("now") Instant now,
            @Param("scope") String scope,
            @Param("kind") String kind,
            @Param("threadId") String threadId,
            @Param("agentId") String agentId,
            @Param("projectId") String projectId,
            Pageable pageable);
}
