package io.agentflow.api.dto;

import io.agentflow.api.entity.MemoryItemEntity;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;

public class MemoryResponse {

    private String id;
    private String tenantId;
    private String projectId;
    private String agentId;
    private String threadId;
    private String userId;
    private String scope;
    private String kind;
    private String content;
    private String sourceRunId;
    private Map<String, Object> metadata;
    private Instant expiresAt;
    private Instant createdAt;
    private Double score;

    public static MemoryResponse fromEntity(MemoryItemEntity entity, Double score) {
        MemoryResponse dto = new MemoryResponse();
        dto.id = entity.getId();
        dto.tenantId = entity.getTenantId();
        dto.projectId = entity.getProjectId();
        dto.agentId = entity.getAgentId();
        dto.threadId = entity.getThreadId();
        dto.userId = entity.getUserId();
        dto.scope = entity.getScope();
        dto.kind = entity.getKind();
        dto.content = entity.getContent();
        dto.sourceRunId = entity.getSourceRunId();
        dto.metadata = entity.getMetadata() == null ? Map.of() : new HashMap<>(entity.getMetadata());
        dto.expiresAt = entity.getExpiresAt();
        dto.createdAt = entity.getCreatedAt();
        dto.score = score;
        return dto;
    }

    public String getId() {
        return id;
    }

    public String getTenantId() {
        return tenantId;
    }

    public String getProjectId() {
        return projectId;
    }

    public String getAgentId() {
        return agentId;
    }

    public String getThreadId() {
        return threadId;
    }

    public String getUserId() {
        return userId;
    }

    public String getScope() {
        return scope;
    }

    public String getKind() {
        return kind;
    }

    public String getContent() {
        return content;
    }

    public String getSourceRunId() {
        return sourceRunId;
    }

    public Map<String, Object> getMetadata() {
        return metadata;
    }

    public Instant getExpiresAt() {
        return expiresAt;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Double getScore() {
        return score;
    }
}
