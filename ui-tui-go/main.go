// ocean-tui — Lipgloss + Bubble Tea terminal UI for Ocean.
//
// Build: cd ui-tui-go && go build -o ../bin/ocean-tui .
// Run:   OCEAN_PROJECT_ROOT=. OCEAN_TAIL=1 ./bin/ocean-tui
package main

import (
	"fmt"
	"os"
	"strings"
	"time"

	"charm.land/lipgloss/v2"
	"github.com/charmbracelet/bubbles/viewport"
	tea "github.com/charmbracelet/bubbletea"
)

type msgKind int

const (
	msgTick msgKind = iota
	msgTail
	msgQuit
)

type tickMsg struct{}
type tailBatchMsg struct{ lines []tailLine }

type model struct {
	projectRoot string
	mode        string
	viewport    viewport.Model
	feed        []string
	status      string
	statusOK    bool
	tail        *fileTail
	width       int
	height      int
}

func initialModel() model {
	root := os.Getenv("OCEAN_PROJECT_ROOT")
	if root == "" {
		root, _ = os.Getwd()
	}
	mode := "api"
	if os.Getenv("OCEAN_TAIL") == "1" || os.Getenv("OCEAN_TAIL_MODE") == "1" {
		mode = "tail"
	}
	vp := viewport.New(80, 20)
	vp.Style = lipgloss.NewStyle()
	return model{
		projectRoot: root,
		mode:        mode,
		viewport:    vp,
		status:      "Starting…",
		tail:        newFileTail(root),
		feed:        []string{renderSystem("Ready — press ? for help, q to quit")},
	}
}

func (m model) Init() tea.Cmd {
	return tea.Batch(tea.Tick(3*time.Second, func(t time.Time) tea.Msg { return tickMsg{} }))
}

func (m model) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "q":
			return m, tea.Quit
		case "?":
			m.appendFeed(renderHelp())
			m.syncViewport()
			return m, nil
		}
	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
		headerH := 6
		statusH := 3
		m.viewport.Width = msg.Width - 2
		m.viewport.Height = msg.Height - headerH - statusH - 2
		m.syncViewport()
		return m, nil
	case tickMsg:
		lines := m.tail.poll()
		if len(lines) > 0 {
			m.mode = "tail"
			for _, ln := range lines {
				title := ln.Source
				if ln.Kind != "" {
					title = ln.Source + "/" + ln.Kind
				}
				if len(ln.TS) >= 19 {
					title += " · " + ln.TS[11:19]
				}
				m.appendFeed(renderBubble(title, ln.Message, ln.Source))
			}
			m.status = fmt.Sprintf("Tail · %d new", len(lines))
			m.statusOK = true
			m.syncViewport()
		}
		return m, tea.Tick(3*time.Second, func(t time.Time) tea.Msg { return tickMsg{} })
	}
	var cmd tea.Cmd
	m.viewport, cmd = m.viewport.Update(msg)
	return m, cmd
}

func (m *model) appendFeed(block string) {
	m.feed = append(m.feed, block)
	if len(m.feed) > 120 {
		m.feed = m.feed[len(m.feed)-120:]
	}
}

func (m *model) syncViewport() {
	m.viewport.SetContent(strings.Join(m.feed, "\n\n"))
	m.viewport.GotoBottom()
}

func (m model) View() string {
	if m.width == 0 {
		return "Loading…\n"
	}
	header := renderHeader(m.projectRoot, m.mode)
	stat := statusStyle.Render(m.status)
	if m.statusOK {
		stat = lipgloss.NewStyle().Inherit(statusStyle).Foreground(colorOK).Render("● " + m.status)
	}
	return lipgloss.JoinVertical(lipgloss.Left,
		header,
		m.viewport.View(),
		stat,
		inputStyle.Render("Tail mode — q quit · ? help"),
	)
}

func renderSystem(s string) string {
	return lipgloss.NewStyle().Foreground(colorMuted).Render("  ◦ " + s)
}

func main() {
	p := tea.NewProgram(initialModel(), tea.WithAltScreen())
	if _, err := p.Run(); err != nil {
		fmt.Fprintf(os.Stderr, "ocean-tui: %v\n", err)
		os.Exit(1)
	}
}
