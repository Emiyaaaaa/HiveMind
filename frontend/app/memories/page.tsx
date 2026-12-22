"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { api } from "@/lib/api";
import {
  MEMORY_KINDS,
  MEMORY_SCOPES,
  SCOPE_ID_FIELD,
  scopeId,
} from "@/lib/memories";
import type {
  MemoryCreateInput,
  MemoryItem,
  MemoryKind,
  MemoryScope,
} from "@/lib/types";

interface Filters {
  q: string;
  scope: MemoryScope | "";
  kind: MemoryKind | "";
  limit: number;
}

function MemoryRow({
  item,
  focused,
}: {
  item: MemoryItem;
  focused: boolean;
}) {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const forget = useMutation({
    mutationFn: () => api.deleteMemory(item.id),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["memories"] });
    },
    onError: (err) => setError(String(err)),
  });

  const long = item.content.length > 180;
  const shown = expanded ? item.content : item.content.slice(0, 180);
  const scopeValue = scopeId(item);
  const metadata = item.metadata ?? {};

  return (
    <tr
      className={
        focused
          ? "hover:bg-bg/50 align-top bg-accent/5 outline outline-1 outline-accent/40"
          : "hover:bg-bg/50 align-top"
      }
    >
      <td className="px-4 py-3 font-mono text-xs">
        <span className="break-all">{item.id}</span>
        {focused ? (
          <div className="mt-1 text-accent">linked from a run</div>
        ) : null}
      </td>
      <td className="px-4 py-3 whitespace-nowrap">
        <div>{item.scope}</div>
        {scopeValue ? (
          <div className="font-mono text-[11px] text-muted break-all max-w-[10rem]">
            {scopeValue}
          </div>
        ) : null}
      </td>
      <td className="px-4 py-3 whitespace-nowrap font-mono text-xs">
        {item.kind}
      </td>
      <td className="px-4 py-3 min-w-[16rem]">
        <p className="text-sm whitespace-pre-wrap break-words">
          {shown}
          {long && !expanded ? "…" : ""}
        </p>
        {long ? (
          <button
            type="button"
            className="mt-1 text-xs text-accent hover:underline"
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? "Collapse" : "Show full content"}
          </button>
        ) : null}
        {expanded ? (
          <dl className="mt-2 space-y-1 text-[11px] text-muted">
            <div>
              <dt className="inline font-mono">metadata: </dt>
              <dd className="inline break-all">
                {Object.keys(metadata).length
                  ? JSON.stringify(metadata)
                  : "—"}
              </dd>
            </div>
            <div>
              <dt className="inline font-mono">expires_at: </dt>
              <dd className="inline">{item.expires_at ?? "never"}</dd>
            </div>
          </dl>
        ) : null}
      </td>
      <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">
        {item.score != null ? item.score.toFixed(3) : "—"}
      </td>
      <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">
        {item.source_run_id ? (
          <Link
            className="font-mono hover:text-accent"
            href={`/runs/${item.source_run_id}`}
          >
            {item.source_run_id.slice(0, 12)}…
          </Link>
        ) : (
          "—"
        )}
        <div>{new Date(item.created_at).toLocaleString()}</div>
      </td>
      <td className="px-4 py-3 text-right whitespace-nowrap">
        <button
          type="button"
          className="rounded bg-bad/20 text-bad px-2.5 py-1 text-xs hover:bg-bad/30 disabled:opacity-50"
          disabled={forget.isPending}
          onClick={() => forget.mutate()}
        >
          {forget.isPending ? "Forgetting…" : "Forget"}
        </button>
        {error ? <p className="text-bad text-xs mt-2">{error}</p> : null}
      </td>
    </tr>
  );
}

function PinMemoryForm({ onCreated }: { onCreated: () => void }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState("");
  const [kind, setKind] = useState<MemoryKind>("fact");
  const [scope, setScope] = useState<MemoryScope>("agent");
  const [scopeValue, setScopeValue] = useState("");
  const [expiresAt, setExpiresAt] = useState("");

  const create = useMutation({
    mutationFn: (body: MemoryCreateInput) => api.createMemory(body),
    onSuccess: () => {
      setContent("");
      setScopeValue("");
      setExpiresAt("");
      setOpen(false);
      onCreated();
      void queryClient.invalidateQueries({ queryKey: ["memories"] });
    },
  });

  const idField = SCOPE_ID_FIELD[scope];

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!content.trim() || !scopeValue.trim()) return;
    const body: MemoryCreateInput = {
      content: content.trim(),
      kind,
      scope,
      [idField]: scopeValue.trim(),
    };
    if (expiresAt) {
      const parsed = new Date(expiresAt);
      if (!Number.isNaN(parsed.getTime())) body.expires_at = parsed.toISOString();
    }
    create.mutate(body);
  }

  if (!open) {
    return (
      <button
        type="button"
        className="rounded border border-accent/40 text-accent px-3 py-1.5 text-sm hover:bg-accent/10"
        onClick={() => setOpen(true)}
      >
        Pin a memory
      </button>
    );
  }

  return (
    <form
      onSubmit={submit}
      className="rounded-lg border border-border bg-surface p-4 space-y-3"
    >
      <div className="flex items-center justify-between">
        <h2 className="font-medium text-sm">Pin a memory</h2>
        <button
          type="button"
          className="text-xs text-muted hover:text-text"
          onClick={() => setOpen(false)}
        >
          Cancel
        </button>
      </div>
      <label className="block text-xs text-muted">
        Content
        <textarea
          className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
          rows={3}
          maxLength={8000}
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder="A fact or preference the agent should remember"
        />
      </label>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block text-xs text-muted">
          Kind
          <select
            className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
            value={kind}
            onChange={(event) => setKind(event.target.value as MemoryKind)}
          >
            {MEMORY_KINDS.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs text-muted">
          Scope
          <select
            className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
            value={scope}
            onChange={(event) => {
              setScope(event.target.value as MemoryScope);
              setScopeValue("");
            }}
          >
            {MEMORY_SCOPES.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs text-muted">
          {idField} <span className="text-bad">*</span>
          <input
            className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text font-mono"
            value={scopeValue}
            onChange={(event) => setScopeValue(event.target.value)}
            placeholder={idField}
          />
        </label>
      </div>
      <div className="flex items-end justify-between gap-3">
        <label className="block text-xs text-muted">
          Expires at (optional)
          <input
            type="datetime-local"
            className="mt-1 rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
            value={expiresAt}
            onChange={(event) => setExpiresAt(event.target.value)}
          />
        </label>
        <button
          type="submit"
          className="rounded bg-accent/20 text-accent px-3 py-1.5 text-sm hover:bg-accent/30 disabled:opacity-50"
          disabled={create.isPending || !content.trim() || !scopeValue.trim()}
        >
          {create.isPending ? "Storing…" : "Store memory"}
        </button>
      </div>
      {create.error ? (
        <p className="text-bad text-xs">{String(create.error)}</p>
      ) : null}
    </form>
  );
}

function MemoryInspector() {
  const searchParams = useSearchParams();
  const focus = searchParams.get("focus");
  const [filters, setFilters] = useState<Filters>({
    q: "",
    scope: "",
    kind: "",
    limit: 50,
  });
  const [debouncedQ, setDebouncedQ] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQ(filters.q), 300);
    return () => clearTimeout(timer);
  }, [filters.q]);

  const memories = useQuery({
    queryKey: [
      "memories",
      { q: debouncedQ, scope: filters.scope, kind: filters.kind, limit: filters.limit },
    ],
    queryFn: () =>
      api.listMemories({
        q: debouncedQ,
        scope: filters.scope || undefined,
        kind: filters.kind || undefined,
        limit: filters.limit,
      }),
  });

  const items = memories.data ?? [];
  const kinds = new Set(items.map((item) => item.kind));

  return (
    <div className="max-w-6xl mx-auto space-y-4">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold">Memory inspector</h1>
          <p className="text-xs text-muted mt-1">
            Scoped L2/L3 memory rows. Search, inspect what was injected into a
            run, pin a fact, or forget a stale one.
          </p>
        </div>
        <span className="text-xs text-muted whitespace-nowrap">
          {items.length} row{items.length === 1 ? "" : "s"}
          {kinds.size > 0 ? ` · ${[...kinds].join(", ")}` : ""}
        </span>
      </header>

      <div className="rounded-lg border border-border bg-surface p-4 space-y-3">
        <div className="grid gap-3 sm:grid-cols-[1fr_auto_auto_auto]">
          <label className="block text-xs text-muted">
            Search
            <input
              className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
              value={filters.q}
              onChange={(event) =>
                setFilters((prev) => ({ ...prev, q: event.target.value }))
              }
              placeholder="content query (pgvector or token overlap)"
            />
          </label>
          <label className="block text-xs text-muted">
            Scope
            <select
              className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
              value={filters.scope}
              onChange={(event) =>
                setFilters((prev) => ({
                  ...prev,
                  scope: event.target.value as MemoryScope | "",
                }))
              }
            >
              <option value="">all</option>
              {MEMORY_SCOPES.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs text-muted">
            Kind
            <select
              className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
              value={filters.kind}
              onChange={(event) =>
                setFilters((prev) => ({
                  ...prev,
                  kind: event.target.value as MemoryKind | "",
                }))
              }
            >
              <option value="">all</option>
              {MEMORY_KINDS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs text-muted">
            Limit
            <select
              className="mt-1 w-full rounded border border-border bg-bg px-2 py-1.5 text-sm text-text"
              value={filters.limit}
              onChange={(event) =>
                setFilters((prev) => ({
                  ...prev,
                  limit: Number(event.target.value),
                }))
              }
            >
              <option value={20}>20</option>
              <option value={50}>50</option>
            </select>
          </label>
        </div>
        {focus ? (
          <p className="text-xs text-accent">
            Linked memory <span className="font-mono">{focus}</span> is
            highlighted when present in the current result set. Clear filters if
            it is hidden.
          </p>
        ) : null}
      </div>

      <PinMemoryForm
        onCreated={() =>
          setFilters((prev) => ({ ...prev, q: "", scope: "", kind: "" }))
        }
      />

      {memories.isLoading ? (
        <p className="text-muted">Loading…</p>
      ) : memories.error ? (
        <p className="text-bad">Failed to load memories: {String(memories.error)}</p>
      ) : items.length > 0 ? (
        <table className="w-full text-sm border border-border rounded-lg overflow-hidden bg-surface">
          <thead className="text-left text-muted bg-bg">
            <tr>
              <th className="px-4 py-2 font-medium">Id</th>
              <th className="px-4 py-2 font-medium">Scope</th>
              <th className="px-4 py-2 font-medium">Kind</th>
              <th className="px-4 py-2 font-medium">Content</th>
              <th className="px-4 py-2 font-medium">Score</th>
              <th className="px-4 py-2 font-medium">Source</th>
              <th className="px-4 py-2 font-medium text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.map((item) => (
              <MemoryRow key={item.id} item={item} focused={focus === item.id} />
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-muted text-sm">
          No memories match these filters.{" "}
          <Link href="/runs" className="hover:text-accent">
            Browse runs
          </Link>{" "}
          or pin one above.
        </p>
      )}
    </div>
  );
}

export default function MemoriesPage() {
  return (
    <Suspense fallback={<p className="text-muted">Loading…</p>}>
      <MemoryInspector />
    </Suspense>
  );
}
