package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

type tailLine struct {
	TS      string
	Source  string
	Kind    string
	Message string
}

type fileTail struct {
	projectRoot string
	eventsPath  string
	chatPath    string
	eventsOff   int64
	chatOff     int64
}

func newFileTail(root string) *fileTail {
	ft := &fileTail{
		projectRoot: root,
		chatPath:    filepath.Join(root, ".ocean", "chat.jsonl"),
	}
	logs := filepath.Join(root, "logs")
	entries, _ := os.ReadDir(logs)
	var candidates []string
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		name := e.Name()
		if strings.HasPrefix(name, "events-") && strings.HasSuffix(name, ".jsonl") {
			candidates = append(candidates, filepath.Join(logs, name))
		}
	}
	sort.Slice(candidates, func(i, j int) bool {
		ai, _ := os.Stat(candidates[i])
		aj, _ := os.Stat(candidates[j])
		return ai.ModTime().After(aj.ModTime())
	})
	if len(candidates) > 0 {
		ft.eventsPath = candidates[0]
	}
	return ft
}

func (f *fileTail) poll() []tailLine {
	var out []tailLine
	if f.eventsPath != "" {
		out = append(out, f.readJSONL(f.eventsPath, "events", &f.eventsOff)...)
	}
	out = append(out, f.readJSONL(f.chatPath, "chat", &f.chatOff)...)
	return out
}

func (f *fileTail) readJSONL(path, source string, off *int64) []tailLine {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	if int64(len(data)) <= *off {
		return nil
	}
	chunk := string(data[*off:])
	*off = int64(len(data))
	var lines []tailLine
	for _, line := range strings.Split(chunk, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		var obj map[string]any
		if json.Unmarshal([]byte(line), &obj) != nil {
			lines = append(lines, tailLine{TS: time.Now().Format(time.RFC3339), Source: source, Message: line})
			continue
		}
		ts, _ := obj["ts"].(string)
		if ts == "" {
			ts, _ = obj["timestamp"].(string)
		}
		msg, _ := obj["message"].(string)
		if msg == "" {
			msg, _ = obj["text"].(string)
		}
		if msg == "" {
			b, _ := json.Marshal(obj)
			msg = string(b)
		}
		kind, _ := obj["kind"].(string)
		lines = append(lines, tailLine{TS: ts, Source: source, Kind: kind, Message: msg})
	}
	return lines
}
