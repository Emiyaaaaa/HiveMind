package io.agentflow.api.dto;

import io.agentflow.api.entity.ProjectEntity;
import java.time.Instant;

public class ProjectResponse {

    private String id;
    private String tenantId;
    private String name;
    private String description;
    private Instant createdAt;
    private Instant updatedAt;

    public static ProjectResponse fromEntity(ProjectEntity entity) {
        ProjectResponse dto = new ProjectResponse();
        dto.id = entity.getId();
        dto.tenantId = entity.getTenantId();
        dto.name = entity.getName();
        dto.description = entity.getDescription();
        dto.createdAt = entity.getCreatedAt();
        dto.updatedAt = entity.getUpdatedAt();
        return dto;
    }

    public String getId() {
        return id;
    }

    public String getTenantId() {
        return tenantId;
    }

    public String getName() {
        return name;
    }

    public String getDescription() {
        return description;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Instant getUpdatedAt() {
        return updatedAt;
    }
}
