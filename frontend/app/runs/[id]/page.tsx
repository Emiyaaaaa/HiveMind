"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";

import { ApprovalAudit } from "@/components/ApprovalAudit";
import { ApprovalPanel } from "@/components/ApprovalPanel";
import { CheckpointPanel } from "@/components/CheckpointPanel";
import { EventStream } from "@/components/EventStream";
import { MemoryHitsPanel } from "@/components/MemoryHitsPanel";
import { MessagesPanel } from "@/components/MessagesPanel";
import { StatusBadge } from "@/components/StatusBadge";
import { StepTimeline } from "@/components/StepTimeline";
import { TokenCostSummary } from "@/components/TokenCostSummary";
import { ToolCallPanel } from "@/components/ToolCallPanel";
import { isWaitingHuman } from "@/lib/approval";
import { checkpointsByStep } from "@/lib/checkpoints";
import { api } from "@/lib/api";
import { useRunWithLiveUpdates } from "@/lib/useRunLiveSync";

interface PageProps {
  params: Promise<{ id: string }>;
}

export default function RunDetailPage({ params }: PageProps) {
  const { id } = use(params);
  const queryClient = useQueryClient();
  const run = useRunWithLiveUpdates(id);

  const cancel = useMutation({
    mutationFn: () => api.cancelRun(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["run", id] });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["run-audit", id] });
    },
  });

  if (run.isLoading) return <p className="text-muted">Loading…</p>;
  if (run.error || !run.data)
    return <p className="text-bad">Failed to load run: {String(run.error)}</p>;

  const r = run.data;
  const stepCheckpoints = checkpointsByStep(r.steps, r.checkpoints);

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <header className="flex items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="text-xs text-muted font-mono">{r.id}</div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-semibold">
              Run · <span className="font-mono">{r.adapter}</span>
            </h1>
            <StatusBadge status={r.status} />
          </div>
          <div className="text-xs text-muted">
            agent <span className="font-mono">{r.agent_id}</span>
            {r.thread_id ? (
              <>
                {" "}
                · thread{" "}
                <Link
                  href={`/threads/${r.thread_id}`}
                  className="font-mono hover:text-accent"
                >
                  {r.thread_id}
                </Link>
              </>
            ) : null}{" "}
            · created {new Date(r.created_at).toLocaleString()}
          </div>
        </div>
        <div className="flex gap-2">
          {(run.isLive || isWaitingHuman(r.status)) && (
            <button
              className="rounded border border-bad/40 text-bad px-3 py-1.5 text-sm hover:bg-bad/10"
              onClick={() => cancel.mutate()}
            >
              Cancel
            </button>
          )}
          <Link
            href="/approvals"
            className="rounded border border-border px-3 py-1.5 text-sm hover:bg-surface"
          >
            Approvals
          </Link>
          <Link
            href="/runs"
            className="rounded border border-border px-3 py-1.5 text-sm hover:bg-surface"
          >
            Back
          </Link>
        </div>
      </header>

      {r.error ? (
        <div className="rounded border border-bad/40 bg-bad/10 p-3 text-bad text-sm font-mono">
          {r.error}
        </div>
      ) : null}

      <ApprovalPanel
        runId={id}
        status={r.status}
        output={r.output}
        messages={r.messages}
        checkpoints={r.checkpoints}
      />

      <section className="rounded-lg border border-border bg-surface p-4 space-y-3">
        <h2 className="font-medium">Token &amp; cost</h2>
        <TokenCostSummary usage={r.usage} steps={r.steps} />
      </section>

      <CheckpointPanel
        runId={id}
        status={r.status}
        checkpoints={r.checkpoints}
      />

      <ApprovalAudit runId={id} />

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface p-4 space-y-2">
          <h2 className="font-medium">Input</h2>
          <pre className="text-xs font-mono whitespace-pre-wrap text-muted">
            {JSON.stringify(r.input, null, 2)}
          </pre>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4 space-y-2">
          <h2 className="font-medium">Output</h2>
          <pre className="text-xs font-mono whitespace-pre-wrap text-muted">
            {r.output ? JSON.stringify(r.output, null, 2) : "—"}
          </pre>
        </div>
      </section>

      <StepTimeline
        steps={r.steps}
        checkpointsByStepId={stepCheckpoints}
      />

      <ToolCallPanel steps={r.steps} />

      <MemoryHitsPanel messages={r.messages} />

      <MessagesPanel
        runId={id}
        messages={r.messages}
        messagesTruncated={r.messages_truncated ?? false}
        steps={r.steps}
      />

      <EventStream events={run.events} status={run.streamStatus} />
    </div>
  );
}
