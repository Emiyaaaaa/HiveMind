import type {
  MemoryItem,
  MemoryKind,
  MemoryScope,
  Message,
} from "@/lib/types";

export const MEMORY_SCOPES: MemoryScope[] = [
  "thread",
  "agent",
  "project",
  "user",
];

export const MEMORY_KINDS: MemoryKind[] = [
  "episode",
  "fact",
  "document_chunk",
  "procedure",
];

/** The scope-specific id the API requires when storing a manual memory. */
export const SCOPE_ID_FIELD: Record<
  MemoryScope,
  "thread_id" | "agent_id" | "project_id" | "user_id"
> = {
  thread: "thread_id",
  agent: "agent_id",
  project: "project_id",
  user: "user_id",
};

export function scopeId(item: MemoryItem): string | null {
  return item[SCOPE_ID_FIELD[item.scope]] ?? null;
}

/** Ids recorded by the worker on injected-memory turns, in first-seen order. */
export function memoryHitIds(messages: Message[]): string[] {
  const seen = new Set<string>();
  const ids: string[] = [];
  for (const message of messages) {
    if (message.extra?.kind !== "memory") continue;
    const raw = message.extra.memory_hit_ids;
    if (!Array.isArray(raw)) continue;
    for (const id of raw) {
      if (typeof id === "string" && id && !seen.has(id)) {
        seen.add(id);
        ids.push(id);
      }
    }
  }
  return ids;
}

export function memoryInspectUrl(id: string): string {
  return `/memories?focus=${encodeURIComponent(id)}`;
}
