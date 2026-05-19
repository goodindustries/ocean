/**
 * Lipgloss-inspired layout helpers (chalk + Unicode borders).
 */

import chalk from "chalk";

export type Color = string;

export interface BoxOpts {
  borderColor?: Color;
  fg?: Color;
  bg?: Color;
  paddingX?: number;
  paddingY?: number;
  marginBottom?: number;
  rounded?: boolean;
  width?: number;
}

const ROUNDED = { tl: "╭", tr: "╮", bl: "╰", br: "╯", h: "─", v: "│" };
const NORMAL = { tl: "┌", tr: "┐", bl: "└", br: "┘", h: "─", v: "│" };

function padRight(line: string, w: number): string {
  return line.length >= w ? line : line + " ".repeat(w - line.length);
}

/** Bordered block (declarative, lipgloss-style). */
export function box(content: string, opts: BoxOpts = {}): string {
  const {
    borderColor = "#3A4A5A",
    fg = "#E8ECF0",
    bg,
    paddingX = 1,
    paddingY = 0,
    marginBottom = 0,
    rounded = true,
    width,
  } = opts;

  const b = rounded ? ROUNDED : NORMAL;
  const contentLines = content.split("\n");
  const textWidth = width
    ? width - paddingX * 2
    : Math.max(1, ...contentLines.map((l) => l.length));

  const inner: string[] = [];
  for (let i = 0; i < paddingY; i++) inner.push("");
  for (const line of contentLines) {
    inner.push(padRight(line, textWidth));
  }
  for (let i = 0; i < paddingY; i++) inner.push("");

  const frameW = textWidth + paddingX * 2;
  const border = (s: string) => chalk.hex(borderColor)(s);
  const paint = (s: string) => {
    const t = chalk.hex(fg)(s);
    return bg ? chalk.bgHex(bg)(t) : t;
  };

  const top = border(b.tl + b.h.repeat(frameW) + b.tr);
  const bottom = border(b.bl + b.h.repeat(frameW) + b.br);
  const side = (line: string) => {
    const body = paint(" ".repeat(paddingX) + line + " ".repeat(paddingX));
    return border(b.v) + body + border(b.v);
  };

  const block = [top, ...inner.map(side), bottom].join("\n");
  return marginBottom > 0 ? block + "\n".repeat(marginBottom) : block;
}

export function divider(width: number, color = "#2A3544"): string {
  const w = Math.max(20, Math.min(width, 80));
  return chalk.hex(color)("─".repeat(w));
}

export function chip(label: string, color: Color, bg?: Color): string {
  const inner = ` ${label} `;
  if (bg) return chalk.bgHex(bg).hex(color).bold(inner);
  return chalk.hex(color).bold(inner);
}
