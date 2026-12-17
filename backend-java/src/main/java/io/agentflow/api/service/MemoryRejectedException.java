package io.agentflow.api.service;

public class MemoryRejectedException extends RuntimeException {

    public MemoryRejectedException(String message) {
        super(message);
    }
}
