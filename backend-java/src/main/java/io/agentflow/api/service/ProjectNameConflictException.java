package io.agentflow.api.service;

public class ProjectNameConflictException extends RuntimeException {

    public ProjectNameConflictException() {
        super("Project name already exists");
    }
}
