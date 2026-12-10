package io.agentflow.api.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.nullable;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import io.agentflow.api.dto.MemoryCreateRequest;
import io.agentflow.api.dto.MemoryResponse;
import io.agentflow.api.entity.MemoryItemEntity;
import io.agentflow.api.repository.MemoryItemRepository;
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
import org.springframework.data.domain.Pageable;

class MemoryServiceTest {

    @BeforeEach
    void setPrincipal() {
        TenantContext.set(new AuthPrincipal("tenant-a", Role.OPERATOR, "ops"));
    }

    @AfterEach
    void clearPrincipal() {
        TenantContext.clear();
    }

    @Test
    void searchRanksOverlapAboveRecency() {
        MemoryItemRepository repo = mock(MemoryItemRepository.class);
        MemoryItemEntity older = item("old", "unrelated note", Instant.parse("2026-01-01T00:00:00Z"));
        MemoryItemEntity newer = item("new", "ALPHA-42 was approved", Instant.parse("2026-01-02T00:00:00Z"));
        when(repo.findCandidates(
                        any(),
                        any(),
                        nullable(String.class),
                        nullable(String.class),
                        nullable(String.class),
                        nullable(String.class),
                        nullable(String.class),
                        any(Pageable.class)))
                .thenReturn(List.of(newer, older));

        List<MemoryResponse> hits = new MemoryService(repo).search("ALPHA-42", null, null, null, null, 20);

        assertThat(hits).extracting(MemoryResponse::getId).containsExactly("new", "old");
        assertThat(hits.getFirst().getScore()).isGreaterThan(hits.get(1).getScore());
    }

    @Test
    void storeRejectsMissingScope() {
        MemoryCreateRequest request = new MemoryCreateRequest();
        request.setContent("a fact");
        request.setKind("fact");

        assertThatThrownBy(() -> new MemoryService(mock(MemoryItemRepository.class)).store(request))
                .isInstanceOf(MemoryRejectedException.class)
                .hasMessage("scope is required (thread, agent, project, or user)");
    }

    @Test
    void storePersistsFactForCurrentTenant() {
        MemoryItemRepository repo = mock(MemoryItemRepository.class);
        when(repo.save(any())).thenAnswer(call -> call.getArgument(0));
        MemoryCreateRequest request = new MemoryCreateRequest();
        request.setContent("  FACT-BLUE-77  ");
        request.setKind("fact");
        request.setScope("agent");
        request.setAgentId("agent-a");

        MemoryResponse saved = new MemoryService(repo).store(request);

        assertThat(saved.getTenantId()).isEqualTo("tenant-a");
        assertThat(saved.getContent()).isEqualTo("FACT-BLUE-77");
        assertThat(saved.getScope()).isEqualTo("agent");
        assertThat(saved.getKind()).isEqualTo("fact");
        assertThat(saved.getScore()).isNull();
    }

    @Test
    void deleteMissesAnotherTenant() {
        MemoryItemRepository repo = mock(MemoryItemRepository.class);
        when(repo.findByIdAndTenantId("mem-1", "tenant-a")).thenReturn(Optional.empty());

        assertThatThrownBy(() -> new MemoryService(repo).delete("mem-1"))
                .isInstanceOf(MemoryNotFoundException.class)
                .hasMessage("Memory not found: mem-1");
    }

    @Test
    void viewerCannotStore() {
        TenantContext.set(new AuthPrincipal("tenant-a", Role.VIEWER, "view"));
        MemoryCreateRequest request = new MemoryCreateRequest();
        request.setContent("secret");
        request.setScope("agent");
        request.setAgentId("agent-a");

        assertThatThrownBy(() -> new MemoryService(mock(MemoryItemRepository.class)).store(request))
                .isInstanceOf(ForbiddenException.class);
    }

    @Test
    void emptyQueryKeepsRecencyOrder() {
        assertThat(MemoryService.score("", "anything", 0)).isEqualTo(1.0);
        assertThat(MemoryService.score("", "anything", 1)).isLessThan(1.0);
    }

    private static MemoryItemEntity item(String id, String content, Instant createdAt) {
        MemoryItemEntity entity = new MemoryItemEntity();
        entity.setId(id);
        entity.setTenantId("tenant-a");
        entity.setScope("thread");
        entity.setKind("episode");
        entity.setContent(content);
        entity.setCreatedAt(createdAt);
        return entity;
    }
}
