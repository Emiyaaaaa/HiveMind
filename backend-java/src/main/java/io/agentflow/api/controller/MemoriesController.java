package io.agentflow.api.controller;

import io.agentflow.api.dto.DocumentIngestRequest;
import io.agentflow.api.dto.DocumentIngestResponse;
import io.agentflow.api.dto.DocumentSummaryResponse;
import io.agentflow.api.dto.MemoryCreateRequest;
import io.agentflow.api.dto.MemoryResponse;
import io.agentflow.api.service.MemoryService;
import java.util.List;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/v1/memories")
public class MemoriesController {

    private final MemoryService service;

    public MemoriesController(MemoryService service) {
        this.service = service;
    }

    @GetMapping
    public List<MemoryResponse> search(
            @RequestParam(defaultValue = "") String q,
            @RequestParam(required = false) String scope,
            @RequestParam(required = false) String kind,
            @RequestParam(name = "thread_id", required = false) String threadId,
            @RequestParam(name = "agent_id", required = false) String agentId,
            @RequestParam(defaultValue = "20") int limit) {
        return service.search(q, scope, kind, threadId, agentId, limit);
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public MemoryResponse create(@RequestBody MemoryCreateRequest payload) {
        return service.store(payload);
    }

    @PostMapping("/documents")
    @ResponseStatus(HttpStatus.CREATED)
    public DocumentIngestResponse ingestDocument(@RequestBody DocumentIngestRequest payload) {
        return service.ingestDocument(payload);
    }

    @GetMapping("/documents")
    public List<DocumentSummaryResponse> listDocuments() {
        return service.listDocuments();
    }

    @DeleteMapping("/documents/{documentId}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void deleteDocument(@PathVariable String documentId) {
        service.deleteDocument(documentId);
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable String id) {
        service.delete(id);
    }
}
