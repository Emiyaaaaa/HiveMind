package io.agentflow.api.controller;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import io.agentflow.api.config.AgentflowProperties;
import io.agentflow.api.config.JacksonConfig;
import io.agentflow.api.config.PropertiesConfig;
import io.agentflow.api.dto.MemoryResponse;
import io.agentflow.api.dto.ProjectResponse;
import io.agentflow.api.entity.MemoryItemEntity;
import io.agentflow.api.entity.ProjectEntity;
import io.agentflow.api.security.AuthFilter;
import io.agentflow.api.service.MemoryNotFoundException;
import io.agentflow.api.service.MemoryRejectedException;
import io.agentflow.api.service.MemoryService;
import io.agentflow.api.service.ProjectNameConflictException;
import io.agentflow.api.service.ProjectService;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(controllers = {ProjectsController.class, MemoriesController.class})
@Import({
    JacksonConfig.class,
    PropertiesConfig.class,
    AgentflowProperties.class,
    AuthFilter.class,
    GlobalExceptionHandler.class
})
@TestPropertySource(
        properties = {
            "agentflow.auth.enabled=true",
            "agentflow.auth.keys[0].key=admin-a",
            "agentflow.auth.keys[0].tenant-id=tenant-a",
            "agentflow.auth.keys[0].role=admin",
            "agentflow.auth.keys[1].key=viewer-a",
            "agentflow.auth.keys[1].tenant-id=tenant-a",
            "agentflow.auth.keys[1].role=viewer",
        })
class ProjectsAndMemoriesWebTest {

    @Autowired
    MockMvc mvc;

    @MockBean
    ProjectService projects;

    @MockBean
    MemoryService memories;

    @Test
    void createProjectReturns201() throws Exception {
        when(projects.create(any())).thenReturn(project("proj-1", "billing"));

        mvc.perform(
                        post("/v1/projects")
                                .header("X-Api-Key", "admin-a")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"billing\",\"description\":\"invoices\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.id").value("proj-1"))
                .andExpect(jsonPath("$.tenant_id").value("tenant-a"))
                .andExpect(jsonPath("$.name").value("billing"));
    }

    @Test
    void duplicateProjectNameIs409() throws Exception {
        when(projects.create(any())).thenThrow(new ProjectNameConflictException());

        mvc.perform(
                        post("/v1/projects")
                                .header("X-Api-Key", "admin-a")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"billing\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.detail").value("Project name already exists"));
    }

    @Test
    void blankProjectNameIs422() throws Exception {
        mvc.perform(
                        post("/v1/projects")
                                .header("X-Api-Key", "admin-a")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"  \"}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.detail").exists());
    }

    @Test
    void viewerCanListProjects() throws Exception {
        when(projects.list()).thenReturn(List.of(project("proj-1", "billing")));

        mvc.perform(get("/v1/projects").header("X-Api-Key", "viewer-a"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].name").value("billing"));
    }

    @Test
    void createMemoryReturns201() throws Exception {
        when(memories.store(any())).thenReturn(memory("mem-1"));

        mvc.perform(
                        post("/v1/memories")
                                .header("X-Api-Key", "admin-a")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"content\":\"FACT-BLUE-77\",\"kind\":\"fact\",\"scope\":\"agent\",\"agent_id\":\"agent-a\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.id").value("mem-1"))
                .andExpect(jsonPath("$.content").value("FACT-BLUE-77"))
                .andExpect(jsonPath("$.kind").value("fact"));
    }

    @Test
    void rejectedMemoryIs422() throws Exception {
        when(memories.store(any()))
                .thenThrow(new MemoryRejectedException("scope is required (thread, agent, project, or user)"));

        mvc.perform(
                        post("/v1/memories")
                                .header("X-Api-Key", "admin-a")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"content\":\"orphan\"}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.detail")
                        .value("scope is required (thread, agent, project, or user)"));
    }

    @Test
    void searchAndDeleteMemory() throws Exception {
        when(memories.search(eq("ALPHA"), eq(null), eq(null), eq("thread-1"), eq(null), eq(20)))
                .thenReturn(List.of(memory("mem-1")));
        org.mockito.Mockito.doThrow(new MemoryNotFoundException("missing"))
                .when(memories)
                .delete("missing");

        mvc.perform(
                        get("/v1/memories")
                                .header("X-Api-Key", "viewer-a")
                                .param("q", "ALPHA")
                                .param("thread_id", "thread-1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].id").value("mem-1"));

        mvc.perform(delete("/v1/memories/missing").header("X-Api-Key", "admin-a"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.detail").value("Memory not found: missing"));
    }

    private static ProjectResponse project(String id, String name) {
        ProjectEntity entity = new ProjectEntity();
        entity.setId(id);
        entity.setTenantId("tenant-a");
        entity.setName(name);
        entity.setCreatedAt(Instant.parse("2026-01-01T00:00:00Z"));
        entity.setUpdatedAt(Instant.parse("2026-01-01T00:00:00Z"));
        return ProjectResponse.fromEntity(entity);
    }

    private static MemoryResponse memory(String id) {
        MemoryItemEntity entity = new MemoryItemEntity();
        entity.setId(id);
        entity.setTenantId("tenant-a");
        entity.setScope("agent");
        entity.setKind("fact");
        entity.setContent("FACT-BLUE-77");
        entity.setAgentId("agent-a");
        entity.setCreatedAt(Instant.parse("2026-01-01T00:00:00Z"));
        return MemoryResponse.fromEntity(entity, null);
    }
}
