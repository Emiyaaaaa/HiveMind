package io.agentflow.api.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import io.agentflow.api.dto.ProjectCreateRequest;
import io.agentflow.api.dto.ProjectResponse;
import io.agentflow.api.entity.ProjectEntity;
import io.agentflow.api.repository.ProjectRepository;
import io.agentflow.api.security.AuthPrincipal;
import io.agentflow.api.security.ForbiddenException;
import io.agentflow.api.security.Role;
import io.agentflow.api.security.TenantContext;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataIntegrityViolationException;

class ProjectServiceTest {

    @BeforeEach
    void setPrincipal() {
        TenantContext.set(new AuthPrincipal("tenant-a", Role.ADMIN, "admin"));
    }

    @AfterEach
    void clearPrincipal() {
        TenantContext.clear();
    }

    @Test
    void createAssignsCallerTenant() {
        ProjectRepository repo = mock(ProjectRepository.class);
        when(repo.saveAndFlush(any())).thenAnswer(call -> {
            ProjectEntity entity = call.getArgument(0);
            entity.setId("proj-1");
            return entity;
        });
        ProjectCreateRequest request = new ProjectCreateRequest();
        request.setName("billing");
        request.setDescription("invoices");

        ProjectResponse created = new ProjectService(repo).create(request);

        assertThat(created.getId()).isEqualTo("proj-1");
        assertThat(created.getTenantId()).isEqualTo("tenant-a");
        assertThat(created.getName()).isEqualTo("billing");
        assertThat(created.getDescription()).isEqualTo("invoices");
    }

    @Test
    void duplicateNameIsConflict() {
        ProjectRepository repo = mock(ProjectRepository.class);
        when(repo.saveAndFlush(any())).thenThrow(new DataIntegrityViolationException("dup"));
        ProjectCreateRequest request = new ProjectCreateRequest();
        request.setName("billing");

        assertThatThrownBy(() -> new ProjectService(repo).create(request))
                .isInstanceOf(ProjectNameConflictException.class)
                .hasMessage("Project name already exists");
    }

    @Test
    void listIsTenantScoped() {
        ProjectRepository repo = mock(ProjectRepository.class);
        ProjectEntity own = project("p1", "tenant-a", "own");
        when(repo.findAllByTenantIdOrderByCreatedAtDesc("tenant-a")).thenReturn(List.of(own));

        List<ProjectResponse> listed = new ProjectService(repo).list();

        assertThat(listed).extracting(ProjectResponse::getId).containsExactly("p1");
    }

    @Test
    void missingProjectIsNotFound() {
        ProjectRepository repo = mock(ProjectRepository.class);
        when(repo.findByIdAndTenantId("missing", "tenant-a")).thenReturn(Optional.empty());

        assertThatThrownBy(() -> new ProjectService(repo).get("missing"))
                .isInstanceOf(ProjectNotFoundException.class)
                .hasMessage("Project not found");
    }

    @Test
    void viewerCannotCreate() {
        TenantContext.set(new AuthPrincipal("tenant-a", Role.VIEWER, "view"));
        ProjectCreateRequest request = new ProjectCreateRequest();
        request.setName("billing");

        assertThatThrownBy(() -> new ProjectService(mock(ProjectRepository.class)).create(request))
                .isInstanceOf(ForbiddenException.class);
    }

    private static ProjectEntity project(String id, String tenantId, String name) {
        ProjectEntity entity = new ProjectEntity();
        entity.setId(id);
        entity.setTenantId(tenantId);
        entity.setName(name);
        entity.setCreatedAt(Instant.parse("2026-01-01T00:00:00Z"));
        return entity;
    }
}
