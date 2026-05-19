package main

import (
	"strings"

	"charm.land/lipgloss/v2"
)

// Ocean palette — Charm Lipgloss v2 (https://github.com/charmbracelet/lipgloss)
var (
	colorBase    = lipgloss.Color("#0B1219")
	colorSurface = lipgloss.Color("#121A24")
	colorBorder  = lipgloss.Color("#2A3A4D")
	colorAccent  = lipgloss.Color("#5BC4E0")
	colorMuted   = lipgloss.Color("#6B7A8C")
	colorText    = lipgloss.Color("#E8ECF0")
	colorOK      = lipgloss.Color("#7DD3A5")
	colorWarn    = lipgloss.Color("#F0C674")
)

type personaStyle struct {
	emoji  string
	style  lipgloss.Style
}

var personas = map[string]personaStyle{
	"ocean":  {emoji: "🌊", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#5BC4E0")).Background(lipgloss.Color("#0D1A25")).BorderForeground(lipgloss.Color("#3A6A8A"))},
	"user":   {emoji: "👤", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#F3EEE0")).Background(lipgloss.Color("#1A1E26")).BorderForeground(lipgloss.Color("#4A5058"))},
	"moroni": {emoji: "🧭", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#A8C4E0")).Background(lipgloss.Color("#141E2A")).BorderForeground(lipgloss.Color("#3A5A7A"))},
	"q":      {emoji: "🛠️", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#7DD3A5")).Background(lipgloss.Color("#121E18")).BorderForeground(lipgloss.Color("#2A5A40"))},
	"edna":   {emoji: "🎨", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#D0A0E8")).Background(lipgloss.Color("#1E1424")).BorderForeground(lipgloss.Color("#5A3A6A"))},
	"mario":  {emoji: "🚢", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#8BB4F0")).Background(lipgloss.Color("#141824")).BorderForeground(lipgloss.Color("#3A4A7A"))},
	"tony":   {emoji: "🔥", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#F09080")).Background(lipgloss.Color("#241414")).BorderForeground(lipgloss.Color("#6A3A3A"))},
	"events": {emoji: "📡", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#9BB8D0")).Background(lipgloss.Color("#101820")).BorderForeground(lipgloss.Color("#3A5060"))},
	"chat":   {emoji: "💬", style: lipgloss.NewStyle().Foreground(lipgloss.Color("#C8D4E0")).Background(lipgloss.Color("#141A20")).BorderForeground(lipgloss.Color("#404850"))},
}

func persona(id string) personaStyle {
	if p, ok := personas[strings.ToLower(id)]; ok {
		return p
	}
	return personaStyle{
		emoji: "•",
		style: lipgloss.NewStyle().Foreground(colorText).Background(colorSurface).BorderForeground(colorBorder),
	}
}

var (
	headerStyle = lipgloss.NewStyle().
			Bold(true).
			Foreground(colorAccent).
			Background(colorSurface).
			Padding(0, 2).
			Border(lipgloss.RoundedBorder()).
			BorderForeground(colorAccent).
			MarginBottom(1)

	statusStyle = lipgloss.NewStyle().
			Foreground(colorMuted).
			Background(colorBase).
			Padding(0, 1).
			Border(lipgloss.NormalBorder()).
			BorderForeground(colorBorder)

	helpStyle = lipgloss.NewStyle().
			Foreground(colorText).
			Border(lipgloss.RoundedBorder()).
			BorderForeground(colorBorder).
			Padding(1, 2).
			MarginBottom(1)

	inputStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(colorAccent).
			Padding(0, 1)
)

func renderBubble(title, body, actorID string) string {
	p := persona(actorID)
	block := lipgloss.NewStyle().
		Inherit(p.style).
		Border(lipgloss.RoundedBorder()).
		Padding(0, 2).
		MarginBottom(1).
		Width(72)
	titleLine := lipgloss.NewStyle().Bold(true).Inherit(p.style).Render(p.emoji + " " + title)
	return block.Render(titleLine + "\n\n" + body)
}

func renderHeader(projectRoot string, mode string) string {
	modeChip := lipgloss.NewStyle().Foreground(colorOK).Render("live")
	if mode == "tail" {
		modeChip = lipgloss.NewStyle().Foreground(colorWarn).Render("tail")
	}
	title := lipgloss.NewStyle().Bold(true).Foreground(colorAccent).Render("Ocean")
	path := lipgloss.NewStyle().Foreground(colorMuted).Render(truncate(projectRoot, 52))
	return headerStyle.Render(
		title + "  " + modeChip + "\n" +
			path + "\n" +
			lipgloss.NewStyle().Foreground(colorMuted).Render("/help · /round · /plan · /exit"),
	)
}

func renderHelp() string {
	body := lipgloss.JoinVertical(lipgloss.Left,
		cmdRow("/prd: <text>", "set product vision"),
		cmdRow("/plan", "generate plan"),
		cmdRow("/round", "proposal round"),
		cmdRow("/status", "project state"),
		cmdRow("/new", "clear"),
		cmdRow("/exit", "quit"),
	)
	return helpStyle.Render(body)
}

func cmdRow(cmd, desc string) string {
	return lipgloss.NewStyle().Foreground(colorAccent).Width(16).Render(cmd) +
		lipgloss.NewStyle().Foreground(colorMuted).Render(desc)
}

func truncate(s string, max int) string {
	if len(s) <= max {
		return s
	}
	return "…" + s[len(s)-(max-1):]
}
