# ocean-tui (Go + Lipgloss)

Terminal UI for Ocean using [Charm Lipgloss v2](https://github.com/charmbracelet/lipgloss) and Bubble Tea.

## Build

```bash
cd ui-tui-go
go mod tidy
go build -o ../bin/ocean-tui .
```

`ocean serve` prefers `bin/ocean-tui` when executable; otherwise it falls back to the Node `ui-tui/`.

## Run

```bash
OCEAN_PROJECT_ROOT=/path/to/repo OCEAN_TAIL=1 ../bin/ocean-tui
```

Keys: `q` quit · `?` help
