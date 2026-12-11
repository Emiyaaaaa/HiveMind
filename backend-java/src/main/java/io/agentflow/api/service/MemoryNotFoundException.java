package io.agentflow.api.service;

public class MemoryNotFoundException extends RuntimeException {

    public MemoryNotFoundException(String memoryId) {
        super("Memory not found: " + memoryId);
    }
}
