//go:build !windows

package main

import (
	"os/exec"
	"runtime"
)

// Na macOS běží běžně nativní spouštěč Cocoa. Přímé spuštění Go
// binárky z Terminálu ponechává pro vývoj možnost otevřít prohlížeč.
func showWindow(url string, _ *app) error {
	program := "xdg-open"
	if runtime.GOOS == "darwin" {
		program = "/usr/bin/open"
	}
	if err := exec.Command(program, url).Start(); err != nil {
		return err
	}
	select {}
}
