// Desktopový průvodce: prohlížeč kreslí rozhraní, Go běží lokálně a Pi
// provádí instalaci. Embed přibalí stránku i instalační archiv do binárky.
package main

import (
	"crypto/rand"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
)

//go:embed ui/* recovery_bootstrap.py recovery.tar
var embedded embed.FS

var checkStamp = regexp.MustCompile(`^[a-f0-9]{64}$`)

type setup struct {
	Address             string `json:"address"`
	Port                int    `json:"port"`
	Languages           string `json:"languages"`
	Offline             bool   `json:"offline"`
	Recovery            string `json:"recovery"`
	DeleteConversations bool   `json:"deleteConversations"`
	ResetPairing        bool   `json:"resetPairing"`
	InstallRetro        bool   `json:"installRetro"`
}

type request struct {
	setup
	Action        string `json:"action"`
	Fingerprint   string `json:"fingerprint"`
	Auth          string `json:"auth"`
	KeyPath       string `json:"keyPath"`
	KeyData       []byte `json:"keyData"`
	KeyPassphrase string `json:"keyPassphrase"`
	SSHPassword   string `json:"sshPassword"`
	SudoPassword  string `json:"sudoPassword"`
}

type report struct {
	State    string   `json:"state"`
	Action   string   `json:"action"`
	Step     int      `json:"step"`
	Lines    []string `json:"lines"`
	Ready    bool     `json:"ready"`
	Recovery string   `json:"recovery"`
	Phase    string   `json:"phase,omitempty"`
	Substep  *int     `json:"substep,omitempty"`
}

type app struct {
	// Server obsluhuje každý požadavek souběžně. Zámek chrání stav, který
	// společně používají požadavky z prohlížeče a běžící instalace.
	mu         sync.Mutex
	report     report
	lastCheck  setup
	lastPin    string
	stamp      string
	lastRun    string
	pinDir     string
	reportPath string
}

func (a *app) current() report {
	a.mu.Lock()
	defer a.mu.Unlock()
	current := a.report
	current.Lines = append([]string(nil), current.Lines...)
	return current
}

func (a *app) appendLog(line string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.report.Lines = append(a.report.Lines, line)
	if len(a.report.Lines) > 400 {
		a.report.Lines = a.report.Lines[1:]
	}
}

func (a *app) phase(label string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.report.Phase = label
}

func (a *app) substep(step, percent int) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.report.Step == step && percent >= 0 && percent <= 100 &&
		(a.report.Substep == nil || percent >= *a.report.Substep) {
		a.report.Substep = &percent
	}
}

func (a *app) step(step int) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if step > a.report.Step && step <= 9 {
		a.report.Step = step
		a.report.Phase = ""
		a.report.Substep = nil
	}
}

func (a *app) start(job request, pin string) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.report.State == "running" {
		return errors.New("An installer job is already running")
	}
	stamp := ""
	runID := hex.EncodeToString(randomBytes())
	if job.Action == "install" {
		// Zkouška patří ke konkrétní identitě brány a zvoleným možnostem.
		// Na Pi se navíc těsně před zápisem znovu porovná otisk souborů.
		if a.stamp == "" || a.lastCheck != job.setup || a.lastPin != pin {
			return errors.New("Run a successful dry run with this gate and these options first")
		}
		stamp = a.stamp
		runID = a.lastRun
	}
	a.stamp = ""
	a.report = report{State: "running", Action: job.Action, Recovery: job.Recovery}
	// Gorutina nechá HTTP požadavek skončit hned. Stránka mezitím čte
	// protokol přes status a může se obnovit i během instalace.
	go func() {
		defer clear(job.KeyData)
		result, err := a.run(job, pin, stamp, runID)
		if err != nil {
			a.appendLog(err.Error())
		}
		a.mu.Lock()
		defer a.mu.Unlock()
		if err != nil {
			a.report.State = "failed"
		} else {
			a.report.State = "succeeded"
			if job.Action == "check" && result != "" {
				a.lastCheck, a.lastPin, a.stamp = job.setup, pin, result
				a.lastRun = runID
				a.report.Ready = true
			}
		}
		if err := a.saveReport(); err != nil {
			a.report.Lines = append(a.report.Lines, "Could not save this report locally.")
		}
	}()
	return nil
}

// Na disk se ukládá jen dokončený, očištěný report. Nastavení přihlášení
// a kontrolní otisk pro další instalaci zůstávají v paměti.
func (a *app) saveReport() error {
	if a.reportPath == "" {
		return nil
	}
	dir := filepath.Dir(a.reportPath)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, "report-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	err = errors.Join(json.NewEncoder(file).Encode(a.report), file.Close())
	if err != nil {
		return err
	}
	return os.Rename(file.Name(), a.reportPath)
}

func (a *app) api(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost || r.Header.Get("Origin") != "http://"+r.Host ||
		r.Header.Get("Content-Type") != "application/json" {
		http.Error(w, "Invalid local request", http.StatusForbidden)
		return
	}
	send := func(data map[string]any, err error) {
		w.Header().Set("Content-Type", "application/json")
		if err != nil {
			w.WriteHeader(http.StatusBadRequest)
			data = map[string]any{"error": err.Error()}
		}
		_ = json.NewEncoder(w).Encode(data)
	}
	var job request
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 370<<10)).Decode(&job); err != nil {
		send(nil, errors.New("Invalid installer request"))
		return
	}
	switch job.Action {
	case "status":
		send(map[string]any{"report": a.current()}, nil)
		return
	case "last-report":
		var saved report
		data, err := os.ReadFile(a.reportPath)
		if err == nil && json.Unmarshal(data, &saved) == nil {
			send(map[string]any{"report": saved}, nil)
		} else {
			send(map[string]any{"report": nil}, nil)
		}
		return
	case "discover":
		send(map[string]any{"gates": discover(r.Context())}, nil)
		return
	case "quit":
		if a.current().State == "running" {
			send(nil, errors.New("Wait for the running job to finish"))
			return
		}
		send(map[string]any{"ok": true}, nil)
		time.AfterFunc(300*time.Millisecond, func() { os.Exit(0) })
		return
	case "force-quit":
		send(map[string]any{"ok": true}, nil)
		time.AfterFunc(300*time.Millisecond, func() { os.Exit(0) })
		return
	}

	endpoint, err := job.setup.endpoint()
	if err != nil {
		send(nil, err)
		return
	}
	if job.Action == "probe" || job.Action == "trust" {
		pin, kind, err := observedKey(endpoint)
		if err == nil {
			err = a.checkPin(endpoint, pin, job.Fingerprint, job.Action == "trust")
		}
		send(map[string]any{"fingerprint": pin, "keyType": kind, "trusted": a.savedPin(endpoint) == pin}, err)
		return
	}
	if job.Action == "inspect" {
		if a.current().State == "running" {
			send(nil, errors.New("Wait for the running operation"))
			return
		}
		job.Languages, job.Offline, job.Recovery = "en", false, "install"
		if err := job.validate(); err != nil {
			send(nil, err)
			return
		}
		pin := a.savedPin(endpoint)
		if pin == "" {
			send(nil, errors.New("Verify and trust this gate's SSH host key first"))
			return
		}
		_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(40 * time.Second))
		status, err := inspectGate(job, pin)
		clear(job.KeyData)
		send(map[string]any{"installation": status}, err)
		return
	}
	if job.Action != "check" && job.Action != "install" {
		send(nil, errors.New("Unknown installer action"))
		return
	}
	if err := job.validate(); err != nil {
		send(nil, err)
		return
	}
	pin := a.savedPin(endpoint)
	if pin == "" {
		send(nil, errors.New("Verify and trust this gate's SSH host key first"))
		return
	}
	send(map[string]any{"ok": true}, a.start(job, pin))
}

func (a *app) handler(host, secret string) http.Handler {
	ui, _ := fs.Sub(embedded, "ui")
	prefix := "/" + secret + "/"
	mux := http.NewServeMux()
	mux.HandleFunc(prefix+"api", a.api)
	mux.Handle(prefix, http.StripPrefix(prefix, http.FileServer(http.FS(ui))))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Nasloucháme jen na loopbacku. Kontrola Host brání přístupu přes
		// cizí doménu a náhodná cesta svazuje kartu s tímto spuštěním.
		if r.Host != host || !strings.HasPrefix(r.URL.Path, prefix) {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
		mux.ServeHTTP(w, r)
	})
}

func main() {
	// Po vynuceném ukončení nativního okna nesmí zůstat lokální server.
	if os.Getenv("SG1_DESKTOP_PARENT_PID") != "" {
		parent := os.Getppid()
		go func() {
			for {
				time.Sleep(time.Second)
				if os.Getppid() != parent {
					os.Exit(0)
				}
			}
		}()
	}

	dir, err := os.UserConfigDir()
	if err != nil {
		log.Fatal(err)
	}
	config := filepath.Join(dir, "SG1 Spoken Messages Installer")
	a := app{pinDir: filepath.Join(config, "ssh-hosts"), reportPath: filepath.Join(config, "last-report.json"),
		report: report{State: "idle"}}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		log.Fatal(err)
	}
	secret := hex.EncodeToString(randomBytes())
	host := listener.Addr().String()
	url := "http://" + host + "/" + secret + "/"
	fmt.Println(url)
	server := &http.Server{Handler: a.handler(host, secret), ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout: 15 * time.Second, WriteTimeout: 20 * time.Second, IdleTimeout: 30 * time.Second,
		ErrorLog: log.New(io.Discard, "", 0)}
	if os.Getenv("SG1_DESKTOP_NO_BROWSER") == "1" {
		log.Fatal(server.Serve(listener))
	}
	go func() {
		if err := server.Serve(listener); err != nil && err != http.ErrServerClosed {
			log.Fatal(err)
		}
	}()
	if err := showWindow(url, &a); err != nil {
		log.Fatal(err)
	}
}

func randomBytes() []byte {
	secret := make([]byte, 24)
	if _, err := rand.Read(secret); err != nil {
		log.Fatal(err)
	}
	return secret
}
