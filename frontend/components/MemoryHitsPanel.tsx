"use client";

import Link from "next/link";
import { useMemo } from "react";

import { memoryHitIds, memoryInspectUrl } from "@/lib/memories";
import type { Message } from "@/lib/types";

interface Props {
  messages: Message[];
}

/** Audit view for `Message.extra.memory_hit_ids` written by memory recall. */
export function MemoryHitsPanel({ messages }: Props) {
  const hits = useMemo(() => {
    const ids = memoryHitIds(messages);
    return ids.map((id) => ({
      id,
      indexes: messages
        .filter((message) => {
          if (message.extra?.kind !== "memory") return false;
          const raw = message.extra.memory_hit_ids;
          return Array.isArray(raw) && raw.includes(id);
        })
        .map((message) => message.index),
    }));
  }, [messages]);

  if (hits.length === 0) return null;

  return (
    <section className="rounded-lg border border-border bg-surface p-4 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-medium">Injected memory hits</h2>
        <span className="text-xs text-muted">
          {hits.length} hit{hits.length === 1 ? "" : "s"}
        </span>
      </div>
      <p className="text-xs text-muted">
        Ids recorded on this run&apos;s injected-memory turns. Open one in the
        Memory inspector to see its scope, content and metadata.
      </p>
      <ul className="space-y-2">
        {hits.map((hit) => (
          <li
            key={hit.id}
            className="flex items-center justify-between gap-3 rounded border border-border bg-bg px-3 py-2 text-sm"
          >
            <span className="font-mono text-xs break-all">{hit.id}</span>
            <span className="flex items-center gap-3 shrink-0">
              <span className="text-xs text-muted">
                message #{hit.indexes.join(", #")}
              </span>
              <Link
                className="text-xs text-accent hover:underline"
                href={memoryInspectUrl(hit.id)}
              >
                Inspect
              </Link>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
