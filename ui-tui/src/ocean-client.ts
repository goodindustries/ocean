const DEFAULT_BASE = "http://localhost:8000";

export interface TeamMessage {
  actor_id: string;
  actor_name: string;
  role: string;
  phase: string;
  body: string;
  artifacts: Array<{ kind: string; label: string; path: string }>;
}

export interface ChatEntry {
  ts: string;
  message: string;
  response: string;
  team_messages: TeamMessage[];
}

export class OceanClient {
  private base: string;
  public projectRoot: string;

  constructor(base = DEFAULT_BASE, projectRoot = process.cwd()) {
    this.base = base.replace(/\/$/, "");
    this.projectRoot = projectRoot;
  }

  private url(path: string, params: Record<string, string> = {}): string {
    const qs = new URLSearchParams({ project_root: this.projectRoot, ...params }).toString();
    return `${this.base}${path}?${qs}`;
  }

  async healthz(): Promise<boolean> {
    try {
      const r = await fetch(`${this.base}/healthz`);
      return r.ok;
    } catch {
      return false;
    }
  }

  async chatHistory(limit = 60): Promise<ChatEntry[]> {
    const r = await fetch(this.url("/api/chat"));
    if (!r.ok) throw new Error(`/api/chat: ${r.status}`);
    const data = await r.json() as { messages: ChatEntry[] };
    return data.messages.slice(-limit);
  }

  async sendChat(message: string): Promise<ChatEntry | null> {
    const r = await fetch(`${this.base}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_root: this.projectRoot, message }),
    });
    if (!r.ok) return null;
    const data = await r.json() as { chat_entry?: ChatEntry };
    return data.chat_entry ?? null;
  }

  async state(): Promise<Record<string, unknown>> {
    const r = await fetch(this.url("/api/state"));
    if (!r.ok) throw new Error(`/api/state: ${r.status}`);
    return r.json() as Promise<Record<string, unknown>>;
  }
}
