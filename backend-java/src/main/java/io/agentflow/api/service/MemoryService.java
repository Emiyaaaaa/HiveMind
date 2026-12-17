package io.agentflow.api.service;

import io.agentflow.api.dto.MemoryCreateRequest;
import io.agentflow.api.dto.MemoryResponse;
import io.agentflow.api.entity.MemoryItemEntity;
import io.agentflow.api.repository.MemoryItemRepository;
import io.agentflow.api.security.AccessControl;
import io.agentflow.api.security.Role;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Manual memory read/write for {@code /v1/memories}. Episode rows are still
 * written by the Python worker; recall ranking matches {@code EpisodeService.search}.
 */
@Service
public class MemoryService {

    static final int CANDIDATES = 40;
    private static final int CONTENT_LIMIT = 8000;
    private static final Set<String> SCOPES = Set.of("thread", "agent", "project", "user");
    private static final Set<String> KINDS =
            Set.of("episode", "fact", "document_chunk", "procedure");
    private static final Pattern TOKEN = Pattern.compile("[A-Za-z0-9_]+|[\\u4e00-\\u9fff]");

    private final MemoryItemRepository memories;

    public MemoryService(MemoryItemRepository memories) {
        this.memories = memories;
    }

    @Transactional(readOnly = true)
    public List<MemoryResponse> search(
            String query,
            String scope,
            String kind,
            String threadId,
            String agentId,
            int limit) {
        String tenantId = AccessControl.tenantId(Role.VIEWER);
        int capped = Math.max(1, Math.min(limit, 50));
        List<MemoryItemEntity> rows = memories.findCandidates(
                tenantId,
                java.time.Instant.now(),
                blankToNull(scope),
                blankToNull(kind),
                blankToNull(threadId),
                blankToNull(agentId),
                null,
                PageRequest.of(0, CANDIDATES));
        String text = query == null ? "" : query;
        record Scored(MemoryItemEntity item, double score, int index) {}
        List<Scored> ranked = new java.util.ArrayList<>();
        for (int i = 0; i < rows.size(); i++) {
            MemoryItemEntity row = rows.get(i);
            ranked.add(new Scored(row, score(text, row.getContent(), i), i));
        }
        ranked.sort(Comparator.comparingDouble(Scored::score).reversed());
        return ranked.stream()
                .limit(capped)
                .map(scored -> MemoryResponse.fromEntity(scored.item(), scored.score()))
                .toList();
    }

    @Transactional
    public MemoryResponse store(MemoryCreateRequest req) {
        String tenantId = AccessControl.tenantId(Role.OPERATOR);
        String content = req == null || req.getContent() == null ? "" : req.getContent().strip();
        if (content.isEmpty()) {
            throw new MemoryRejectedException("content is empty");
        }
        if (content.length() > CONTENT_LIMIT) {
            throw new MemoryRejectedException("content must be at most 8000 characters");
        }
        String kind = blankToNull(req.getKind());
        if (kind == null) {
            kind = "fact";
        }
        if (!KINDS.contains(kind)) {
            throw new MemoryRejectedException("kind must be one of " + KINDS.stream().sorted().toList());
        }
        String threadId = blankToNull(req.getThreadId());
        String agentId = blankToNull(req.getAgentId());
        String projectId = blankToNull(req.getProjectId());
        String userId = blankToNull(req.getUserId());
        String scope = blankToNull(req.getScope());
        if (scope == null) {
            if (threadId != null) {
                scope = "thread";
            } else if (agentId != null) {
                scope = "agent";
            } else {
                scope = "";
            }
        }
        if (!SCOPES.contains(scope)) {
            throw new MemoryRejectedException("scope is required (thread, agent, project, or user)");
        }
        if ("thread".equals(scope) && threadId == null) {
            throw new MemoryRejectedException("thread scope requires thread_id");
        }
        if ("agent".equals(scope) && agentId == null) {
            throw new MemoryRejectedException("agent scope requires agent_id");
        }
        if ("project".equals(scope) && projectId == null) {
            throw new MemoryRejectedException("project scope requires project_id");
        }
        if ("user".equals(scope) && userId == null) {
            throw new MemoryRejectedException("user scope requires user_id");
        }

        MemoryItemEntity item = new MemoryItemEntity();
        item.setTenantId(tenantId);
        item.setProjectId(projectId);
        item.setAgentId(agentId);
        item.setThreadId(threadId);
        item.setUserId(userId);
        item.setScope(scope);
        item.setKind(kind);
        item.setContent(content);
        item.setExpiresAt(req.getExpiresAt());
        item.setMetadata(req.getMetadata() == null ? new HashMap<>() : new HashMap<>(req.getMetadata()));
        return MemoryResponse.fromEntity(memories.save(item), null);
    }

    @Transactional
    public void delete(String id) {
        String tenantId = AccessControl.tenantId(Role.OPERATOR);
        MemoryItemEntity item = memories
                .findByIdAndTenantId(id, tenantId)
                .orElseThrow(() -> new MemoryNotFoundException(id));
        memories.delete(item);
    }

    static double score(String query, String content, int rank) {
        double recency = 1.0 / (1 + rank);
        Set<String> queryTokens = tokens(query);
        if (queryTokens.isEmpty()) {
            return recency;
        }
        Set<String> contentTokens = tokens(content == null ? "" : content);
        long overlap = queryTokens.stream().filter(contentTokens::contains).count();
        return (overlap / (double) queryTokens.size()) * 0.7 + recency * 0.3;
    }

    private static Set<String> tokens(String text) {
        Set<String> out = new HashSet<>();
        Matcher matcher = TOKEN.matcher(text == null ? "" : text);
        while (matcher.find()) {
            out.add(matcher.group().toLowerCase());
        }
        return out;
    }

    private static String blankToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }
}
