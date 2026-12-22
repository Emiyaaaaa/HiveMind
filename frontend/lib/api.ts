import type {
  Agent,
  AgentQuotaStatus,
  AgentVersion,
  AgentVersionDiff,
  Attachment,
  MemoryCreateInput,
  MemoryItem,
  MemorySearchParams,
  MessagePage,
  RegressionExecution,
  RegressionExecutionResults,
  Run,
  RunAuditEvent,
  RunComparison,
  Thread,
  ThreadMessagePage,
} from "./types";
import { normalizeUsage } from "./usage";

function authHeaders(): Record<string, string> {
  const key = process.env.NEXT_PUBLIC_AGENTFLOW_API_KEY;
  if (!key) return {};
  return { Authorization: `Bearer ${key}` };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${detail}`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function normalizeRun(run: Run): Run {
  return { ...run, usage: normalizeUsage(run.usage) };
}

export const api = {
  listRuns: async () => {
    const runs = await request<Run[]>("/v1/runs");
    return runs.map(normalizeRun);
  },
  getRun: async (id: string) => normalizeRun(await request<Run>(`/v1/runs/${id}`)),
  listRunMessages: async (
    id: string,
    params?: { cursor?: number; limit?: number },
  ) => {
    const search = new URLSearchParams();
    if (params?.cursor != null) {
      search.set("cursor", String(params.cursor));
    }
    if (params?.limit != null) {
      search.set("limit", String(params.limit));
    }
    const query = search.toString();
    return request<MessagePage>(
      `/v1/runs/${id}/messages${query ? `?${query}` : ""}`,
    );
  },
  cancelRun: (id: string) =>
    request<void>(`/v1/runs/${id}/cancel`, { method: "POST" }),
  retryRun: async (id: string, body?: { checkpoint_index?: number }) =>
    normalizeRun(
      await request<Run>(`/v1/runs/${id}/retry`, {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      }),
    ),
  resumeRun: async (id: string, body?: { input?: Record<string, unknown> }) =>
    normalizeRun(
      await request<Run>(`/v1/runs/${id}/resume`, {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      }),
    ),
  getRunAudit: (id: string) =>
    request<RunAuditEvent[]>(`/v1/runs/${id}/audit`),
  createRun: async (body: {
    agent_id: string;
    input: Record<string, unknown>;
    thread_id?: string;
  }) =>
    normalizeRun(
      await request<Run>("/v1/runs", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    ),
  listThreads: () => request<Thread[]>("/v1/threads"),
  getThread: (id: string) => request<Thread>(`/v1/threads/${id}`),
  createThread: (body: {
    agent_id: string;
    title?: string;
    user_id?: string;
  }) =>
    request<Thread>("/v1/threads", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listThreadMessages: async (
    id: string,
    params?: { cursor?: string; limit?: number },
  ) => {
    const search = new URLSearchParams();
    if (params?.cursor != null) {
      search.set("cursor", params.cursor);
    }
    if (params?.limit != null) {
      search.set("limit", String(params.limit));
    }
    const query = search.toString();
    return request<ThreadMessagePage>(
      `/v1/threads/${id}/messages${query ? `?${query}` : ""}`,
    );
  },
  listThreadRuns: async (id: string) => {
    const runs = await request<Run[]>(`/v1/threads/${id}/runs`);
    return runs.map(normalizeRun);
  },
  uploadAttachment: async (file: File, caption?: string) => {
    const body = new FormData();
    body.append("file", file);
    if (caption) body.append("caption", caption);
    const response = await fetch("/api/v1/attachments", {
      method: "POST",
      headers: { ...authHeaders() },
      body,
      cache: "no-store",
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(`${response.status} ${response.statusText}: ${detail}`);
    }
    return response.json() as Promise<Attachment>;
  },
  getAttachment: (id: string) =>
    request<Attachment>(`/v1/attachments/${id}`),
  attachmentContentUrl: (id: string) => `/api/v1/attachments/${id}/content`,
  listAgents: () => request<Agent[]>("/v1/agents"),
  getAgentQuota: (id: string) =>
    request<AgentQuotaStatus>(`/v1/agents/${id}/quota`),
  createAgent: (body: {
    name: string;
    adapter?: string;
    config?: Record<string, unknown>;
    description?: string;
  }) =>
    request<Agent>("/v1/agents", {
      method: "POST",
      body: JSON.stringify({ adapter: "echo", config: {}, ...body }),
    }),
  updateAgent: (
    id: string,
    body: {
      name?: string;
      description?: string | null;
      adapter?: string;
      config?: Record<string, unknown>;
      note?: string;
    },
  ) =>
    request<Agent>(`/v1/agents/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  listAgentVersions: (id: string) =>
    request<AgentVersion[]>(`/v1/agents/${id}/versions`),
  getAgentVersion: (id: string, version: number) =>
    request<AgentVersion>(`/v1/agents/${id}/versions/${version}`),
  diffAgentVersions: (id: string, from: number, to: number) =>
    request<AgentVersionDiff>(
      `/v1/agents/${id}/versions/diff?from=${from}&to=${to}`,
    ),
  restoreAgentVersion: (id: string, version: number) =>
    request<Agent>(`/v1/agents/${id}/versions/${version}/restore`, {
      method: "POST",
    }),
  previewRunComparison: (body: {
    baseline_run_id: string;
    candidate_run_id: string;
  }) =>
    request<RunComparison>("/v1/run-comparisons/preview", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createRegressionExecution: (body: { baseline_run_ids: string[] }) =>
    request<RegressionExecution>("/v1/regression-executions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getRegressionExecution: (executionId: string) =>
    request<RegressionExecution>(`/v1/regression-executions/${executionId}`),
  getRegressionResults: (executionId: string) =>
    request<RegressionExecutionResults>(
      `/v1/regression-executions/${executionId}/results`,
    ),
  listMemories: (params?: MemorySearchParams) => {
    const search = new URLSearchParams();
    if (params?.q) search.set("q", params.q);
    if (params?.scope) search.set("scope", params.scope);
    if (params?.kind) search.set("kind", params.kind);
    if (params?.thread_id) search.set("thread_id", params.thread_id);
    if (params?.agent_id) search.set("agent_id", params.agent_id);
    if (params?.limit != null) search.set("limit", String(params.limit));
    const query = search.toString();
    return request<MemoryItem[]>(`/v1/memories${query ? `?${query}` : ""}`);
  },
  createMemory: (body: MemoryCreateInput) =>
    request<MemoryItem>("/v1/memories", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteMemory: (id: string) =>
    request<void>(`/v1/memories/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
};

export function eventStreamUrl(runId: string): string {
  return `/api/v1/events/${runId}`;
}
