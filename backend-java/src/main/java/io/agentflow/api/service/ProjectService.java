package io.agentflow.api.service;

import io.agentflow.api.dto.ProjectCreateRequest;
import io.agentflow.api.dto.ProjectResponse;
import io.agentflow.api.entity.ProjectEntity;
import io.agentflow.api.repository.ProjectRepository;
import io.agentflow.api.security.AccessControl;
import io.agentflow.api.security.Role;
import java.util.List;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class ProjectService {

    private final ProjectRepository projects;

    public ProjectService(ProjectRepository projects) {
        this.projects = projects;
    }

    @Transactional
    public ProjectResponse create(ProjectCreateRequest req) {
        String tenantId = AccessControl.tenantId(Role.ADMIN);
        ProjectEntity entity = new ProjectEntity();
        entity.setTenantId(tenantId);
        entity.setName(req.getName().trim());
        entity.setDescription(blankToNull(req.getDescription()));
        try {
            return ProjectResponse.fromEntity(projects.saveAndFlush(entity));
        } catch (DataIntegrityViolationException ex) {
            throw new ProjectNameConflictException();
        }
    }

    @Transactional(readOnly = true)
    public List<ProjectResponse> list() {
        String tenantId = AccessControl.tenantId(Role.VIEWER);
        return projects.findAllByTenantIdOrderByCreatedAtDesc(tenantId).stream()
                .map(ProjectResponse::fromEntity)
                .toList();
    }

    @Transactional(readOnly = true)
    public ProjectResponse get(String id) {
        return ProjectResponse.fromEntity(require(id));
    }

    private ProjectEntity require(String id) {
        String tenantId = AccessControl.tenantId(Role.VIEWER);
        return projects
                .findByIdAndTenantId(id, tenantId)
                .orElseThrow(ProjectNotFoundException::new);
    }

    private static String blankToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value;
    }
}
