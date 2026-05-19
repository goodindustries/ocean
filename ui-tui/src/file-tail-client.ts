/**
 * Tail Ocean JSONL feeds without a FastAPI backend.
 * Watches logs/events-*.jsonl (setup) and .ocean/chat.jsonl (round feed).
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

export interface TailLine {
  ts: string;
  source: "events" | "chat";
  kind?: string;
  message: string;
}

function latestFile(dir: string, prefix: string): string | null {
  try {
    const files = readdirSync(dir)
      .filter((f) => f.startsWith(prefix) && f.endsWith(".jsonl"))
      .map((f) => join(dir, f))
      .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
    return files[0] ?? null;
  } catch {
    return null;
  }
}

function parseTs(obj: Record<string, unknown>): string {
  const t = obj.ts ?? obj.timestamp;
  return typeof t === "string" ? t : new Date().toISOString();
}

export class FileTailClient {
  private projectRoot: string;
  private eventsPath: string | null = null;
  private chatPath: string;
  private eventsOffset = 0;
  private chatOffset = 0;

  constructor(projectRoot: string) {
    this.projectRoot = projectRoot;
    this.chatPath = join(projectRoot, ".ocean", "chat.jsonl");
    const logs = join(projectRoot, "logs");
    this.eventsPath = latestFile(logs, "events-");
  }

  poll(): TailLine[] {
    const out: TailLine[] = [];
    if (this.eventsPath) {
      out.push(...this.readJsonl(this.eventsPath, "events", () => this.eventsOffset, (n) => {
        this.eventsOffset = n;
      }));
    }
    out.push(...this.readJsonl(this.chatPath, "chat", () => this.chatOffset, (n) => {
      this.chatOffset = n;
    }));
    return out;
  }

  private readJsonl(
    path: string,
    source: "events" | "chat",
    getOffset: () => number,
    setOffset: (n: number) => void,
  ): TailLine[] {
    let raw: string;
    try {
      raw = readFileSync(path, "utf8");
    } catch {
      return [];
    }
    const lines = raw.split("\n").filter(Boolean);
    const start = getOffset();
    const slice = lines.slice(start);
    setOffset(lines.length);
    const parsed: TailLine[] = [];
    for (const line of slice) {
      try {
        const obj = JSON.parse(line) as Record<string, unknown>;
        const kind = typeof obj.kind === "string" ? obj.kind : undefined;
        const msg =
          typeof obj.message === "string"
            ? obj.message
            : typeof obj.text === "string"
              ? obj.text
              : JSON.stringify(obj);
        parsed.push({ ts: parseTs(obj), source, kind, message: msg });
      } catch {
        parsed.push({ ts: new Date().toISOString(), source, message: line });
      }
    }
    return parsed;
  }
}
