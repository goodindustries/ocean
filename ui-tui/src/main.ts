/**
 * ocean-tui — Ocean crew chat in the terminal (Lipgloss-inspired layout).
 */

import {
  Container,
  Editor,
  type EditorTheme,
  matchesKey,
  ProcessTerminal,
  Spacer,
  Text,
  TUI,
} from "@earendil-works/pi-tui";
import chalk from "chalk";
import { OceanClient, type ChatEntry, type TeamMessage } from "./ocean-client.js";
import { FileTailClient, type TailLine } from "./file-tail-client.js";
import {
  editorBorderColor,
  palette,
  personaColor,
  renderHeader,
  renderHelpPanel,
  renderPersonaBubble,
  renderStatusBar,
  renderSystemLine,
} from "./theme.js";

const API_BASE = process.env.OCEAN_API ?? "http://localhost:8000";
const PROJECT_ROOT = process.env.OCEAN_PROJECT_ROOT ?? process.cwd();
const POLL_MS = 3_000;
const TAIL_MODE =
  process.env.OCEAN_TAIL === "1" || process.env.OCEAN_TAIL_MODE === "1";

const terminal = new ProcessTerminal();
const tui = new TUI(terminal);
const client = new OceanClient(API_BASE, PROJECT_ROOT);
const tailClient = new FileTailClient(PROJECT_ROOT);
let useTail = TAIL_MODE;
let uiMode: "api" | "tail" = TAIL_MODE ? "tail" : "api";

const header = new Text(renderHeader(PROJECT_ROOT, uiMode), 0);
tui.addChild(header);
tui.addChild(new Spacer(1));

const chatLog = new Container();
tui.addChild(chatLog);
tui.addChild(new Spacer(1));

const statusLine = new Text(renderStatusBar("Connecting…", false), 0);
tui.addChild(statusLine);

const editorTheme: EditorTheme = {
  borderColor: (s: string) => chalk.hex(editorBorderColor())(s),
  selectList: {
    selectedPrefix: (s: string) => chalk.hex(palette.accent).bold(`▶ ${s}`),
    selectedText: (s: string) => chalk.hex(palette.accent)(s),
    description: (s: string) => chalk.hex(palette.muted)(s),
    scrollInfo: (s: string) => chalk.hex(palette.muted)(s),
    noMatch: (s: string) => chalk.hex(palette.error)(s),
  },
};
const editor = new Editor(tui, editorTheme);
tui.addChild(editor);
tui.setFocus(editor);

function refreshHeader(): void {
  header.setText(renderHeader(PROJECT_ROOT, uiMode));
}

function setStatus(text: string, ok: boolean): void {
  statusLine.setText(renderStatusBar(text, ok));
}

function fmtTs(ts: string): string {
  const t = ts.slice(11, 16);
  return t || ts;
}

function addBlock(text: string): void {
  for (const line of text.split("\n")) {
    chatLog.addChild(new Text(line, 0));
  }
}

function renderEntry(entry: ChatEntry): void {
  addBlock(
    renderPersonaBubble(`You · ${fmtTs(entry.ts)}`, entry.message, "user"),
  );

  const teamMsgs = entry.team_messages ?? [];
  for (const msg of teamMsgs) {
    renderTeamMessage(msg);
  }

  if (!teamMsgs.length && entry.response?.trim()) {
    addBlock(renderPersonaBubble("Ocean", entry.response, "ocean"));
  }
}

function renderTeamMessage(msg: TeamMessage): void {
  const title = `${msg.actor_name} · ${msg.role}`;
  let body = msg.body;
  if (msg.artifacts?.length) {
    const labels = msg.artifacts.map((a) => a.label).join(", ");
    body += `\n\n📎 ${labels}`;
  }
  addBlock(renderPersonaBubble(title, body, msg.actor_id));
}

function addSystem(text: string): void {
  chatLog.addChild(new Text(renderSystemLine(text), 0));
}

function renderTailLine(line: TailLine): void {
  const actor = line.source === "events" ? "events" : "chat";
  const title = line.kind ? `${line.source}/${line.kind} · ${line.ts.slice(11, 19)}` : line.source;
  addBlock(renderPersonaBubble(title, line.message, actor, { maxLines: 14 }));
}

async function handleCommand(input: string): Promise<void> {
  const trimmed = input.trim();

  if (trimmed === "/help") {
    addBlock(renderHelpPanel());
    tui.requestRender();
    return;
  }

  if (trimmed === "/new") {
    chatLog.clear();
    addSystem("Chat cleared.");
    tui.requestRender();
    return;
  }

  if (trimmed === "/exit" || trimmed === "/quit") {
    tui.stop();
    process.exit(0);
  }

  if (trimmed === "/status") {
    addSystem("Fetching project state…");
    tui.requestRender();
    try {
      const state = await client.state();
      const actors = (state.actors as Array<Record<string, string>>) ?? [];
      const lines = [`Project: ${state.project_root}`];
      for (const actor of actors.slice(0, 5)) {
        lines.push(`  ${actor.id ?? "?"} — ${actor.mission ?? ""}`);
      }
      addBlock(renderPersonaBubble("Status", lines.join("\n"), "ocean"));
    } catch (err) {
      addSystem(`Error: ${err}`);
    }
    tui.requestRender();
    return;
  }

  const messageToSend = trimmed.startsWith("/") ? trimmed.slice(1) : trimmed;
  addSystem("Sending…");
  tui.requestRender();

  try {
    const entry = await client.sendChat(messageToSend);
    if (entry) {
      renderEntry(entry);
      lastTs = entry.ts;
    } else {
      addSystem("No response — start backend or set OCEAN_TAIL=1");
    }
  } catch (err) {
    addSystem(`Error: ${err}`);
  }

  tui.requestRender();
}

editor.onSubmit = (text: string) => {
  const trimmed = text.trim();
  if (!trimmed) return;
  void handleCommand(trimmed);
};

tui.addInputListener((data) => {
  if (matchesKey(data, "ctrl+c")) {
    tui.stop();
    process.exit(0);
  }
  return undefined;
});

let lastTs = "";
let pollActive = false;

async function poll(): Promise<void> {
  if (pollActive) return;
  pollActive = true;
  try {
    if (useTail) {
      uiMode = "tail";
      refreshHeader();
      const lines = tailClient.poll();
      if (lines.length > 0) {
        for (const line of lines) renderTailLine(line);
        const last = lines[lines.length - 1]!;
        setStatus(`Tailing JSONL · ${last.ts.slice(11, 19)}`, true);
      } else {
        setStatus("Watching logs/events-*.jsonl + .ocean/chat.jsonl", true);
      }
      tui.requestRender();
      return;
    }

    const healthy = await client.healthz();
    if (!healthy) {
      useTail = true;
      uiMode = "tail";
      refreshHeader();
      setStatus("Backend offline — switched to JSONL tail", false);
      tui.requestRender();
      return;
    }

    uiMode = "api";
    refreshHeader();
    const messages = await client.chatHistory(60);
    const newEntries = messages.filter((m) => m.ts > lastTs);
    if (newEntries.length > 0) {
      for (const entry of newEntries) renderEntry(entry);
      lastTs = newEntries[newEntries.length - 1]!.ts;
      setStatus(`Live · last ${fmtTs(lastTs)}`, true);
    } else {
      setStatus(`Polling · ${lastTs ? fmtTs(lastTs) : "waiting"}`, true);
    }
    tui.requestRender();
  } catch {
    setStatus("Poll error — retrying…", false);
  } finally {
    pollActive = false;
  }
}

tui.start();

void poll().then(() => {
  addSystem("Ready — type /help for commands");
  tui.requestRender();
});

setInterval(() => void poll(), POLL_MS);
