package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

// Přijímáme pouze události daného SSH běhu a dané operace. Červí díru
// odemkne až úplná posloupnost kroků 1–9 a návratový kód SSH 0.
type recoveryEvents struct {
	run, action, phase           string
	previewStep                  int
	step                         int
	plan                         string
	failed                       bool
	unchanged, invalid, verified bool
}

type helperEvent struct {
	Run, Action, Status, Label, Plan, Reason string
	Step                                     int
	Percent                                  *int `json:"percent"`
	Changes                                  []struct{ Path, Change string }
	Services                                 map[string][]string
	RuntimeMoves                             []string `json:"runtime_moves"`
}

func (r *recoveryEvents) accept(line string, a *app) bool {
	var event helperEvent
	if !strings.HasPrefix(line, "{") || json.Unmarshal([]byte(line), &event) != nil || event.Run == "" {
		return false
	}
	if event.Run != r.run || event.Action != r.action {
		r.invalid = true
		return true
	}
	switch event.Status {
	case "subprogress":
		if event.Percent == nil || *event.Percent < 0 || *event.Percent > 100 || event.Step < 0 || event.Step > 8 {
			r.invalid = true
			return true
		}
		a.substep(event.Step, *event.Percent)
	case "preparing":
		// Příprava probíhá ještě před řízenými změnami na bráně.
		if r.step != 0 || r.plan != "" {
			r.invalid = true
			return true
		}
		a.phase(event.Label)
		a.appendLog(event.Label)
	case "preview-progress":
		if r.phase != "check" || r.step != 0 || r.plan != "" ||
			event.Step <= r.previewStep || event.Step < 2 || event.Step > 8 {
			r.invalid = true
			return true
		}
		r.previewStep = event.Step
		a.step(event.Step)
		a.appendLog(event.Label)
	case "preview":
		if r.plan != "" || !checkStamp.MatchString(event.Plan) || r.step != 0 {
			r.invalid = true
			return true
		}
		r.plan = event.Plan
		a.appendLog("Review the proposed changes before confirming.")
		for _, change := range event.Changes {
			a.appendLog(change.Change + " " + change.Path)
		}
		for name, state := range event.Services {
			a.appendLog(name + ": " + strings.Join(state, ", "))
		}
		for _, path := range event.RuntimeMoves {
			a.appendLog("Move private runtime: " + path)
		}
	case "done", "verified":
		if event.Step != r.step+1 || event.Step > 9 || (event.Step == 9) != (event.Status == "verified") {
			r.invalid = true
			return true
		}
		r.step = event.Step
		r.verified = event.Step == 9
		a.step(event.Step)
		a.appendLog(event.Label)
	case "unchanged":
		r.unchanged = true
		a.appendLog("The requested state is already present. No changes were made.")
	case "reverted":
		r.invalid = true
		a.appendLog("The failed transaction was reverted.")
	case "failed":
		r.failed = true
		r.invalid = true
		a.appendLog(event.Reason)
	default:
		r.invalid = true
	}
	return true
}

func (r *recoveryEvents) finish(phase string) (string, error) {
	if r.invalid {
		return "", errors.New("Recovery response was incomplete or inconsistent")
	}
	if phase == "check" {
		if r.unchanged && r.step == 0 && r.plan == "" {
			return "", nil
		}
		if r.plan != "" && r.step == 0 && !r.unchanged {
			return r.plan, nil
		}
	} else if r.step == 9 && r.verified && r.plan == "" {
		return "", nil
	}
	return "", fmt.Errorf("No verified recovery %s result", phase)
}
