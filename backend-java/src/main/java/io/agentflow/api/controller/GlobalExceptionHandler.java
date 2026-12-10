package io.agentflow.api.controller;

import io.agentflow.api.service.AgentNameConflictException;
import io.agentflow.api.service.AgentNotFoundException;
import io.agentflow.api.service.AgentQuotaExceededException;
import io.agentflow.api.service.MemoryNotFoundException;
import io.agentflow.api.service.MemoryRejectedException;
import io.agentflow.api.service.ProjectNameConflictException;
import io.agentflow.api.service.ProjectNotFoundException;
import io.agentflow.api.service.AgentVersionNotFoundException;
import io.agentflow.api.service.AttachmentNotFoundException;
import io.agentflow.api.service.AttachmentTooLargeException;
import io.agentflow.api.service.BatchException;
import io.agentflow.api.service.RegressionExecutionException;
import io.agentflow.api.service.RunComparisonValidationException;
import io.agentflow.api.service.RunConflictException;
import io.agentflow.api.service.RunNotFoundException;
import io.agentflow.api.service.ScheduleException;
import io.agentflow.api.service.ThreadNotFoundException;
import io.agentflow.api.security.ForbiddenException;
import io.agentflow.api.security.UnauthorizedException;
import java.util.Map;
import java.util.stream.Collectors;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

/**
 * Match FastAPI's {@code {"detail": "..."}} error body shape so the frontend
 * does not have to special-case Java responses.
 */
@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<Map<String, String>> handleInvalid(MethodArgumentNotValidException ex) {
        String detail = ex.getBindingResult().getFieldErrors().stream()
                .map(error -> error.getField() + ": " + error.getDefaultMessage())
                .collect(Collectors.joining("; "));
        if (detail.isBlank()) {
            detail = "Validation failed";
        }
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY).body(Map.of("detail", detail));
    }

    @ExceptionHandler(ProjectNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleProjectNotFound(ProjectNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(ProjectNameConflictException.class)
    public ResponseEntity<Map<String, String>> handleProjectNameConflict(ProjectNameConflictException ex) {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(MemoryNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleMemoryNotFound(MemoryNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(MemoryRejectedException.class)
    public ResponseEntity<Map<String, String>> handleMemoryRejected(MemoryRejectedException ex) {
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY)
                .body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(AgentNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleAgentNotFound(AgentNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(AgentVersionNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleAgentVersionNotFound(
            AgentVersionNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(ThreadNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleThreadNotFound(ThreadNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(AttachmentNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleAttachmentNotFound(
            AttachmentNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND)
                .body(Map.of("detail", "Attachment not found: " + ex.getMessage()));
    }

    @ExceptionHandler(AttachmentTooLargeException.class)
    public ResponseEntity<Map<String, String>> handleAttachmentTooLarge(
            AttachmentTooLargeException ex) {
        return ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE)
                .body(Map.of(
                        "detail",
                        "Attachment too large: " + ex.getSize() + " > " + ex.getLimit() + " bytes"));
    }

    @ExceptionHandler(RunNotFoundException.class)
    public ResponseEntity<Map<String, String>> handleRunNotFound(RunNotFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(AgentNameConflictException.class)
    public ResponseEntity<Map<String, String>> handleAgentNameConflict(AgentNameConflictException ex) {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(AgentQuotaExceededException.class)
    public ResponseEntity<Map<String, String>> handleAgentQuotaExceeded(
            AgentQuotaExceededException ex) {
        return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                .body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(RunConflictException.class)
    public ResponseEntity<Map<String, String>> handleRunConflict(RunConflictException ex) {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(RunComparisonValidationException.class)
    public ResponseEntity<Map<String, String>> handleRunComparisonValidation(
            RunComparisonValidationException ex) {
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY)
                .body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(RegressionExecutionException.class)
    public ResponseEntity<Map<String, String>> handleRegressionExecution(
            RegressionExecutionException ex) {
        return ResponseEntity.status(ex.status()).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(BatchException.class)
    public ResponseEntity<Map<String, String>> handleBatch(BatchException ex) {
        return ResponseEntity.status(ex.status()).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(ScheduleException.class)
    public ResponseEntity<Map<String, String>> handleSchedule(ScheduleException ex) {
        return ResponseEntity.status(ex.status()).body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(UnauthorizedException.class)
    public ResponseEntity<Map<String, String>> handleUnauthorized(UnauthorizedException ex) {
        return ResponseEntity.status(HttpStatus.UNAUTHORIZED)
                .header("WWW-Authenticate", "Bearer")
                .body(Map.of("detail", ex.getMessage()));
    }

    @ExceptionHandler(ForbiddenException.class)
    public ResponseEntity<Map<String, String>> handleForbidden(ForbiddenException ex) {
        return ResponseEntity.status(HttpStatus.FORBIDDEN).body(Map.of("detail", ex.getMessage()));
    }
}
