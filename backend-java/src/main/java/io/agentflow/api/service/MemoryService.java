package io.agentflow.api.service;

import com.github.f4b6a3.ulid.UlidCreator;
import io.agentflow.api.dto.DocumentIngestRequest;
import io.agentflow.api.dto.DocumentIngestResponse;
import io.agentflow.api.dto.DocumentSummaryResponse;
import io.agentflow.api.dto.MemoryCreateRequest;
import io.agentflow.api.dto.MemoryResponse;
import io.agentflow.api.entity.MemoryItemEntity;
import io.agentflow.api.repository.MemoryItemRepository;
import io.agentflow.api.security.AccessControl;
import io.agentflow.api.security.Role;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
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

    /** Split a text document into chunk rows sharing one {@code document_id}. */
    @Transactional
    public DocumentIngestResponse ingestDocument(DocumentIngestRequest req) {
        String tenantId = AccessControl.tenantId(Role.OPERATOR);
        String content = req == null || req.getContent() == null ? "" : req.getContent().strip();
        if (content.isEmpty()) {
            throw new MemoryRejectedException("content is empty");
        }
        if (content.length() > 200_000) {
            throw new MemoryRejectedException("content must be at most 200000 characters");
        }
        int chunkSize = req == null ? 800 : req.getChunkSize();
        int overlap = req == null ? 100 : req.getOverlap();
        List<String> chunks = splitText(content, chunkSize, overlap);
        if (chunks.isEmpty()) {
            throw new MemoryRejectedException("content has no usable text");
        }
        if (chunks.size() > 200) {
            throw new MemoryRejectedException("document produces more than 200 chunks");
        }
        String threadId = blankToNull(req.getThreadId());
        String agentId = blankToNull(req.getAgentId());
        String projectId = blankToNull(req.getProjectId());
        String userId = blankToNull(req.getUserId());
        String scope = resolveScope(blankToNull(req.getScope()), threadId, agentId, projectId, userId);

        String documentId = UlidCreator.getUlid().toString();
        String filename = blankToNull(req.getFilename());
        if (filename == null) {
            filename = "document.txt";
        }
        if (filename.length() > 255) {
            filename = filename.substring(0, 255);
        }
        List<String> ids = new ArrayList<>();
        for (int index = 0; index < chunks.size(); index++) {
            MemoryItemEntity item = new MemoryItemEntity();
            item.setTenantId(tenantId);
            item.setProjectId(projectId);
            item.setAgentId(agentId);
            item.setThreadId(threadId);
            item.setUserId(userId);
            item.setScope(scope);
            item.setKind("document_chunk");
            item.setContent(chunks.get(index));
            item.setExpiresAt(req.getExpiresAt());
            Map<String, Object> metadata = new HashMap<>();
            metadata.put("document_id", documentId);
            metadata.put("filename", filename);
            metadata.put("chunk_index", index);
            metadata.put("chunk_count", chunks.size());
            metadata.put("source", "document_ingest");
            item.setMetadata(metadata);
            ids.add(memories.save(item).getId());
        }
        DocumentIngestResponse out = new DocumentIngestResponse();
        out.setDocumentId(documentId);
        out.setFilename(filename);
        out.setScope(scope);
        out.setChunkCount(ids.size());
        out.setItemIds(ids);
        return out;
    }

    @Transactional(readOnly = true)
    public List<DocumentSummaryResponse> listDocuments() {
        String tenantId = AccessControl.tenantId(Role.VIEWER);
        Map<String, DocumentSummaryResponse> grouped = new LinkedHashMap<>();
        for (MemoryItemEntity row : memories.findByTenantIdAndKind(tenantId, "document_chunk")) {
            Object raw = row.getMetadata().get("document_id");
            if (raw == null) {
                continue;
            }
            String documentId = raw.toString();
            DocumentSummaryResponse summary = grouped.get(documentId);
            if (summary == null) {
                summary = new DocumentSummaryResponse();
                summary.setDocumentId(documentId);
                summary.setFilename(String.valueOf(row.getMetadata().getOrDefault("filename", "document.txt")));
                summary.setScope(row.getScope());
                summary.setChunkCount(1);
                summary.setCreatedAt(row.getCreatedAt());
                grouped.put(documentId, summary);
                continue;
            }
            summary.setChunkCount(summary.getChunkCount() + 1);
            Instant created = row.getCreatedAt();
            if (created != null && (summary.getCreatedAt() == null || created.isBefore(summary.getCreatedAt()))) {
                summary.setCreatedAt(created);
            }
        }
        return new ArrayList<>(grouped.values());
    }

    @Transactional
    public void deleteDocument(String documentId) {
        String tenantId = AccessControl.tenantId(Role.OPERATOR);
        List<MemoryItemEntity> rows = memories.findByTenantIdAndKind(tenantId, "document_chunk").stream()
                .filter(row -> documentId.equals(String.valueOf(row.getMetadata().getOrDefault("document_id", ""))))
                .toList();
        if (rows.isEmpty()) {
            throw new MemoryNotFoundException(documentId);
        }
        memories.deleteAll(rows);
    }

    private static String resolveScope(
            String scope, String threadId, String agentId, String projectId, String userId) {
        String resolved = scope;
        if (resolved == null) {
            if (threadId != null) {
                resolved = "thread";
            } else if (agentId != null) {
                resolved = "agent";
            } else {
                resolved = "";
            }
        }
        if (!SCOPES.contains(resolved)) {
            throw new MemoryRejectedException("scope is required (thread, agent, project, or user)");
        }
        if ("thread".equals(resolved) && threadId == null) {
            throw new MemoryRejectedException("thread scope requires thread_id");
        }
        if ("agent".equals(resolved) && agentId == null) {
            throw new MemoryRejectedException("agent scope requires agent_id");
        }
        if ("project".equals(resolved) && projectId == null) {
            throw new MemoryRejectedException("project scope requires project_id");
        }
        if ("user".equals(resolved) && userId == null) {
            throw new MemoryRejectedException("user scope requires user_id");
        }
        return resolved;
    }

    /** Greedy paragraph/sentence packing with a character-level overlap. */
    static List<String> splitText(String text, int chunkSize, int overlap) {
        if (chunkSize < 1 || chunkSize > 4000) {
            throw new MemoryRejectedException("chunk_size must be between 1 and 4000");
        }
        if (overlap < 0 || overlap >= chunkSize) {
            throw new MemoryRejectedException("overlap must be >= 0 and smaller than chunk_size");
        }
        String normalized = text.replace("\r\n", "\n").replace('\r', '\n').strip();
        if (normalized.isEmpty()) {
            return List.of();
        }
        List<String> segments = new ArrayList<>();
        for (String paragraph : normalized.split("\\n\\s*\\n+")) {
            String flat = Arrays.stream(paragraph.split("\\n"))
                    .map(String::trim)
                    .filter(piece -> !piece.isEmpty())
                    .collect(Collectors.joining(" "));
            if (flat.isEmpty()) {
                continue;
            }
            for (String sentence : flat.split("(?<=[。！？.!?；;])")) {
                String piece = sentence.trim();
                while (piece.length() > chunkSize) {
                    segments.add(piece.substring(0, chunkSize));
                    piece = piece.substring(chunkSize - overlap);
                }
                if (!piece.isEmpty()) {
                    segments.add(piece);
                }
            }
        }
        List<String> chunks = new ArrayList<>();
        String current = "";
        for (String segment : segments) {
            String candidate = current.isEmpty() ? segment : (current + " " + segment).trim();
            if (candidate.length() <= chunkSize) {
                current = candidate;
                continue;
            }
            if (!current.isEmpty()) {
                chunks.add(current);
            }
            String tail = overlap > 0 && current.length() > overlap
                    ? current.substring(current.length() - overlap)
                    : "";
            current = tail.isEmpty() ? segment : (tail + " " + segment).trim();
            while (current.length() > chunkSize) {
                chunks.add(current.substring(0, chunkSize));
                current = current.substring(chunkSize - overlap);
            }
        }
        if (!current.isEmpty()) {
            chunks.add(current);
        }
        return chunks;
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
