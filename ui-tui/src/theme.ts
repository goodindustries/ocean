/**
 * Ocean TUI palette — aligned with Charm Lipgloss / Bubble Tea aesthetics.
 */

import chalk from "chalk";
import { box, chip, divider } from "./lipgloss.js";

/** Deep ocean base (terminal-friendly). */
export const palette = {
  base: "#0B1219",
  surface: "#121A24",
  border: "#2A3A4D",
  borderFocus: "#5BC4E0",
  muted: "#6B7A8C",
  text: "#E8ECF0",
  accent: "#5BC4E0",
  accentDim: "#3A8FA8",
  success: "#7DD3A5",
  warn: "#F0C674",
  error: "#F09080",
} as const;

export const PERSONA_COLORS: Record<string, { bg: string; text: string; border: string; emoji: string }> = {
  moroni:  { bg: "#141E2A", text: "#A8C4E0", border: "#3A5A7A", emoji: "🧭" },
  q:       { bg: "#121E18", text: "#7DD3A5", border: "#2A5A40", emoji: "🛠️" },
  edna:    { bg: "#1E1424", text: "#D0A0E8", border: "#5A3A6A", emoji: "🎨" },
  mario:   { bg: "#141824", text: "#8BB4F0", border: "#3A4A7A", emoji: "🚢" },
  tony:    { bg: "#241414", text: "#F09080", border: "#6A3A3A", emoji: "🔥" },
  ocean:   { bg: "#0D1A25", text: "#5BC4E0", border: "#3A6A8A", emoji: "🌊" },
  user:    { bg: "#1A1E26", text: "#F3EEE0", border: "#4A5058", emoji: "👤" },
  events:  { bg: "#101820", text: "#9BB8D0", border: "#3A5060", emoji: "📡" },
  chat:    { bg: "#141A20", text: "#C8D4E0", border: "#404850", emoji: "💬" },
  captain: { bg: "#141E2A", text: "#A8C4E0", border: "#3A5A7A", emoji: "🧭" },
  scrooge: { bg: "#121A16", text: "#A0D4A0", border: "#3A5A40", emoji: "💰" },
};

export function personaColor(actorId: string) {
  return PERSONA_COLORS[actorId.toLowerCase()] ?? {
    bg: "#1A1A1A",
    text: "#CCCCCC",
    border: "#444444",
    emoji: "•",
  };
}

export function renderHeader(projectRoot: string, mode: "api" | "tail"): string {
  const title = chip("Ocean", palette.accent, palette.surface);
  const modeChip =
    mode === "tail"
      ? chip("tail", palette.warn, "#2A2418")
      : chip("live", palette.success, "#142218");
  const path = chalk.hex(palette.muted)(truncatePath(projectRoot, 48));
  const inner = joinLines([
    `${title} ${modeChip}`,
    path,
    chalk.hex(palette.muted)("Commands: /help · /round · /plan · /new · /exit"),
  ]);
  return box(inner, {
    borderColor: palette.borderFocus,
    fg: palette.text,
    bg: palette.surface,
    paddingX: 2,
    paddingY: 1,
    rounded: true,
    marginBottom: 1,
  });
}

export function renderPersonaBubble(
  title: string,
  body: string,
  actorId: string,
  opts?: { maxLines?: number },
): string {
  const c = personaColor(actorId);
  const lines = body.split("\n").slice(0, opts?.maxLines ?? 24);
  const content = joinLines([
    chalk.hex(c.text).bold(`${c.emoji} ${title}`),
    "",
    ...lines.map((l) => chalk.hex(c.text)(l)),
  ]);
  return box(content, {
    borderColor: c.border,
    fg: c.text,
    bg: c.bg,
    paddingX: 2,
    paddingY: 1,
    rounded: true,
    marginBottom: 1,
  });
}

export function renderSystemLine(text: string): string {
  return chalk.hex(palette.muted)(`  ◦ ${text}`);
}

export function renderStatusBar(text: string, ok: boolean): string {
  const dot = ok ? chalk.hex(palette.success)("●") : chalk.hex(palette.warn)("○");
  return box(`${dot} ${text}`, {
    borderColor: palette.border,
    fg: palette.muted,
    paddingX: 1,
    paddingY: 0,
    rounded: false,
  });
}

export function renderHelpPanel(): string {
  const rows = [
    ["/prd: <text>", "set product vision"],
    ["/plan", "generate plan / backlog"],
    ["/round", "one proposal round"],
    ["/status", "project state"],
    ["/new", "clear display"],
    ["/exit", "quit"],
  ];
  const body = rows
    .map(([cmd, desc]) => `${chalk.hex(palette.accent)(cmd.padEnd(14))} ${chalk.hex(palette.muted)(desc)}`)
    .join("\n");
  return box(body, {
    borderColor: palette.border,
    fg: palette.text,
    paddingX: 2,
    paddingY: 1,
    rounded: true,
    marginBottom: 1,
  });
}

export function editorBorderColor(focused = true): string {
  return focused ? palette.borderFocus : palette.border;
}

function joinLines(lines: string[]): string {
  return lines.join("\n");
}

function truncatePath(p: string, max: number): string {
  if (p.length <= max) return p;
  return "…" + p.slice(-(max - 1));
}

// Legacy exports for gradual migration
export function styledLine(text: string, _bg: string, fg: string): string {
  return chalk.hex(fg).bold(` ${text} `);
}

export function systemText(text: string): string {
  return renderSystemLine(text);
}

export function boldLabel(text: string): string {
  return chalk.hex(palette.text).bold(text);
}

export { box, chip, divider };
