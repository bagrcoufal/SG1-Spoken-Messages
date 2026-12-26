package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/netip"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/ssh"
	"golang.org/x/crypto/ssh/agent"
)

func (s setup) endpoint() (string, error) {
	ip, err := netip.ParseAddr(s.Address)
	if err != nil || !ip.Is4() || !ip.IsPrivate() ||
		s.Port < 1 || s.Port > 65535 {
		return "", errors.New("Enter a private IPv4 address and an SSH port")
	}
	return net.JoinHostPort(ip.String(), strconv.Itoa(s.Port)), nil
}

func (r *request) validate() error {
	switch r.Recovery {
	case "install", "update", "rollback", "uninstall", "recover":
	default:
		return errors.New("Unknown recovery operation")
	}
	allowed := map[string]bool{"cs": true, "de": true, "en": true, "fr": true, "pl": true, "sk": true}
	codes := strings.Split(r.Languages, ",")
	nonEnglish := false
	for _, code := range codes {
		if !allowed[code] {
			return errors.New("Select one or more supported voices")
		}
		delete(allowed, code)
		nonEnglish = nonEnglish || code != "en"
	}
	if r.Offline && !nonEnglish {
		return errors.New("For OPUS, select a voice other than English")
	}
	sort.Strings(codes)
	r.Languages = strings.Join(codes, ",")
	// Běžné přihlášení heslem používá stejný účet i pro sudo.
	// Samostatné heslo má přednost; přihlášení klíčem heslo nepřebírá.
	if r.Auth == "password" && r.SudoPassword == "" {
		r.SudoPassword = r.SSHPassword
	}
	if len(r.SudoPassword) > 4096 || strings.ContainsAny(r.SudoPassword, "\r\n\x00") {
		return errors.New("The sudo password must be a single line")
	}
	if len(r.KeyData) > 256<<10 || (len(r.KeyData) != 0 && (r.Auth != "key" || r.KeyPath != "")) {
		return errors.New("Choose one small private SSH key file or enter its path")
	}
	return nil
}

func openSSH(ctx context.Context, endpoint string, config *ssh.ClientConfig) (*ssh.Client, error) {
	// Přednost Ed25519 usnadní porovnání s klíčem běžně zapisovaným OpenSSH.
	config.HostKeyAlgorithms = []string{ssh.KeyAlgoED25519, ssh.KeyAlgoECDSA256,
		ssh.KeyAlgoECDSA384, ssh.KeyAlgoECDSA521, ssh.KeyAlgoRSASHA512, ssh.KeyAlgoRSASHA256}
	raw, err := (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, "tcp", endpoint)
	if err != nil {
		return nil, err
	}
	_ = raw.SetDeadline(time.Now().Add(12 * time.Second))
	conn, channels, requests, err := ssh.NewClientConn(raw, endpoint, config)
	if err != nil {
		raw.Close()
		return nil, err
	}
	_ = raw.SetDeadline(time.Time{})
	return ssh.NewClient(conn, channels, requests), nil
}

func observedKey(endpoint string) (string, string, error) {
	// První spojení slouží jen ke zjištění otisku. Callback přeruší
	// handshake dřív, než by klient mohl poslat přihlašovací údaje.
	var fingerprint, kind string
	client, err := openSSH(context.Background(), endpoint, &ssh.ClientConfig{User: "pi",
		HostKeyCallback: func(_ string, _ net.Addr, key ssh.PublicKey) error {
			fingerprint = ssh.FingerprintSHA256(key)
			kind = key.Type()
			return errors.New("host-key probe stops before authentication")
		},
	})
	if client != nil {
		client.Close()
	}
	if fingerprint != "" {
		return fingerprint, kind, nil
	}
	return "", "", fmt.Errorf("Could not read the Pi's SSH host key: %w", err)
}

func (a *app) pinPath(endpoint string) string {
	name := fmt.Sprintf("%x", sha256.Sum256([]byte(endpoint)))
	return filepath.Join(a.pinDir, name)
}

func (a *app) savedPin(endpoint string) string {
	data, _ := os.ReadFile(a.pinPath(endpoint))
	return strings.TrimSpace(string(data))
}

func (a *app) checkPin(endpoint, observed, approved string, trust bool) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	saved := a.savedPin(endpoint)
	changed := errors.New("The SSH host key changed. Verify the Pi's identity before connecting.")
	if saved != "" {
		if saved != observed || (trust && approved != observed) {
			return changed
		}
		return nil
	}
	if !trust {
		return nil
	}
	if approved == "" || approved != observed {
		return changed
	}
	if err := os.MkdirAll(a.pinDir, 0700); err != nil {
		return err
	}
	path := a.pinPath(endpoint)
	// O_EXCL nedovolí dvěma spuštěným oknům navzájem přepsat důvěru.
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		if errors.Is(err, os.ErrExist) {
			return changed
		}
		return err
	}
	_, err = fmt.Fprintln(file, observed)
	closeErr := file.Close()
	if err := errors.Join(err, closeErr); err != nil {
		_ = os.Remove(path)
		return err
	}
	return nil
}

func (r request) authentication() (ssh.AuthMethod, io.Closer, error) {
	switch r.Auth {
	case "password":
		if r.SSHPassword == "" {
			return nil, nil, errors.New("Enter the SSH password for pi")
		}
		return ssh.Password(r.SSHPassword), nil, nil
	case "agent":
		socket := os.Getenv("SSH_AUTH_SOCK")
		if socket == "" {
			return nil, nil, errors.New("No SSH agent is available. Select a key file or password instead.")
		}
		conn, err := net.DialTimeout("unix", socket, 3*time.Second)
		if err != nil {
			return nil, nil, err
		}
		_ = conn.SetDeadline(time.Now().Add(20 * time.Second))
		return ssh.PublicKeysCallback(agent.NewClient(conn).Signers), conn, nil
	case "key":
		// Soubor vybraný v prohlížeči přijde jen po místní smyčce a je
		// načten do paměti. Při ručním zadání se čte přímo z cesty.
		data := r.KeyData
		if len(data) == 0 {
			path := r.KeyPath
			if strings.HasPrefix(path, "~/") {
				home, err := os.UserHomeDir()
				if err != nil {
					return nil, nil, err
				}
				path = filepath.Join(home, path[2:])
			}
			info, err := os.Stat(path)
			if err != nil || !info.Mode().IsRegular() || info.Size() > 256<<10 {
				return nil, nil, errors.New("Choose a readable private SSH key file or enter its path")
			}
			data, err = os.ReadFile(path)
			if err != nil {
				return nil, nil, errors.New("Could not read the private SSH key")
			}
		}
		defer clear(data)
		var signer ssh.Signer
		var err error
		if r.KeyPassphrase == "" {
			signer, err = ssh.ParsePrivateKey(data)
		} else {
			signer, err = ssh.ParsePrivateKeyWithPassphrase(data, []byte(r.KeyPassphrase))
		}
		if err != nil {
			return nil, nil, errors.New("Could not unlock this key. Check the key format and passphrase.")
		}
		return ssh.PublicKeys(signer), nil, nil
	default:
		return nil, nil, errors.New("Select an SSH authentication method")
	}
}

func pinCallback(pin string) ssh.HostKeyCallback {
	return func(_ string, _ net.Addr, key ssh.PublicKey) error {
		if ssh.FingerprintSHA256(key) != pin {
			return errors.New("SSH host key changed or does not match the confirmed fingerprint")
		}
		return nil
	}
}

func shellArg(s string) string { return "'" + strings.ReplaceAll(s, "'", "'\"'\"'") + "'" }

// Společná obálka pro zjištění stavu i pro řízenou instalaci. Helper dostane
// pouze pevně sestavené argumenty a ověřený balíček.
func recoveryCommand(job request, operation, stamp, runID string) ([]string, []byte) {
	bootstrap, _ := embedded.ReadFile("recovery_bootstrap.py")
	payload, _ := embedded.ReadFile("recovery.tar")
	digest := fmt.Sprintf("%x", sha256.Sum256(payload))
	args := []string{"python3", "-B", "-u", "-c", string(bootstrap), digest,
		operation, "--address", job.Address, "--run", runID, "--languages", job.Languages}
	if job.Offline {
		args = append(args, "--offline")
	}
	if job.InstallRetro && (operation == "install" || operation == "update") {
		args = append(args, "--install-retro")
	}
	if job.ResetPairing && operation == "uninstall" {
		args = append(args, "--reset-pairing")
	}
	if job.DeleteConversations && operation == "uninstall" {
		args = append(args, "--delete-conversations")
	}
	if stamp != "" {
		args = append(args, "--commit", stamp)
	}
	return args, payload
}

type gateInspection struct {
	State    string `json:"state"`
	Rollback bool   `json:"rollback"`
	Retro    string `json:"retro"`
	Name     string `json:"name"`
}

func inspectGate(job request, pin string) (gateInspection, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 35*time.Second)
	defer cancel()
	endpoint, _ := job.setup.endpoint()
	auth, closer, err := job.authentication()
	if err != nil {
		return gateInspection{}, err
	}
	if closer != nil {
		defer closer.Close()
	}
	client, err := openSSH(ctx, endpoint, &ssh.ClientConfig{User: "pi",
		Auth: []ssh.AuthMethod{auth}, HostKeyCallback: pinCallback(pin)})
	if err != nil {
		return gateInspection{}, fmt.Errorf("SSH connection failed: %w", err)
	}
	defer client.Close()
	stop := context.AfterFunc(ctx, func() { client.Close() })
	defer stop()
	session, err := client.NewSession()
	if err != nil {
		return gateInspection{}, err
	}
	defer session.Close()
	runID := fmt.Sprintf("%x", randomBytes())
	job.Languages, job.Offline = "en", false
	args, payload := recoveryCommand(job, "inspect", "", runID)
	for i := range args {
		args[i] = shellArg(args[i])
	}
	session.Stdin = io.MultiReader(strings.NewReader(job.SudoPassword+"\n"), bytes.NewReader(payload))
	output, err := session.Output(strings.Join(args, " "))
	for line := range strings.SplitSeq(string(output), "\n") {
		var event struct {
			Run, Action, Status, Reason string
			gateInspection
		}
		if json.Unmarshal([]byte(line), &event) == nil && event.Run == runID && event.Action == "inspect" {
			if event.Status == "failed" {
				return gateInspection{}, errors.New(event.Reason)
			}
			if event.Status == "inspection" && err == nil {
				switch event.State {
				case "clean", "managed", "unmanaged", "pending":
					return event.gateInspection, nil
				}
			}
		}
	}
	return gateInspection{}, errors.New("Could not inspect SG1 installation. Check SSH and the optional sudo password.")
}

func (a *app) run(job request, pin, stamp, runID string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Minute)
	defer cancel()
	endpoint, _ := job.setup.endpoint()
	auth, closer, err := job.authentication()
	if err != nil {
		return "", err
	}
	if closer != nil {
		defer closer.Close()
	}
	client, err := openSSH(ctx, endpoint, &ssh.ClientConfig{User: "pi",
		Auth: []ssh.AuthMethod{auth}, HostKeyCallback: pinCallback(pin)})
	if err != nil {
		return "", fmt.Errorf("SSH connection failed: %w", err)
	}
	defer client.Close()
	stop := context.AfterFunc(ctx, func() { client.Close() })
	defer stop()

	a.appendLog("Connected to " + endpoint + " as pi. SSH host key verified.")
	if job.Action == "check" {
		a.step(1)
	} else {
		a.phase("SSH verified. Preparing the operation…")
	}
	session, err := client.NewSession()
	if err != nil {
		return "", err
	}
	defer session.Close()
	args, payload := recoveryCommand(job, job.Recovery, stamp, runID)
	for i, arg := range args {
		args[i] = shellArg(arg)
	}
	// SSH stdin má nejdřív řádek pro sudo, potom náš archiv. Heslo se
	// nedává do příkazu ani do souboru. Na Pi ho přečte recovery_bootstrap.py.
	session.Stdin = io.MultiReader(strings.NewReader(job.SudoPassword+"\n"), bytes.NewReader(payload))
	stdout, err := session.StdoutPipe()
	if err != nil {
		return "", err
	}
	stderr, err := session.StderrPipe()
	if err != nil {
		return "", err
	}
	if err := session.Start(strings.Join(args, " ")); err != nil {
		return "", err
	}
	var readers sync.WaitGroup
	recovery := recoveryEvents{run: runID, action: job.Recovery, phase: job.Action}
	// Oba proudy je potřeba číst souběžně, aby zaplněný stderr nezastavil
	// instalátor. Strojové události vyhodnocujeme pouze na stdout.
	read := func(stream io.Reader, protocol bool) {
		defer readers.Done()
		scanner := bufio.NewScanner(stream)
		scanner.Buffer(make([]byte, 4096), 1024*1024)
		for scanner.Scan() {
			line := scanner.Text()
			if protocol && recovery.accept(line, a) {
				continue
			}
			for _, secret := range []string{job.SSHPassword, job.SudoPassword, job.KeyPassphrase} {
				if secret != "" {
					line = strings.ReplaceAll(line, secret, "[redacted]")
				}
			}
			a.appendLog(line)
		}
		if scanner.Err() != nil {
			a.appendLog("Could not read the complete installer log.")
			_, _ = io.Copy(io.Discard, stream)
		}
	}
	readers.Add(2)
	go read(stdout, true)
	go read(stderr, false)
	readers.Wait()
	if err := session.Wait(); err != nil {
		if job.Action == "check" && recovery.failed {
			return "", errors.New("Preview stopped. See the installation report for the reason.")
		}
		return "", fmt.Errorf("The Pi did not confirm completion: %w", err)
	}
	result, err := recovery.finish(job.Action)
	if err == nil && job.Action == "check" {
		a.step(9)
	}
	return result, err
}
