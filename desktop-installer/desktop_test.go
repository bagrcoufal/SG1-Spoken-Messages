package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"strings"
	"sync/atomic"
	"testing"

	"golang.org/x/crypto/ssh"
)

func TestDiscoveryUsesOnlyTheLocal24(t *testing.T) {
	addresses := neighbors(netip.MustParsePrefix("192.168.9.4/16"))
	if len(addresses) != 253 || addresses[0] != "192.168.9.1" || addresses[len(addresses)-1] != "192.168.9.254" {
		t.Fatalf("Unexpected neighborhood: %v", addresses)
	}
	for _, ip := range addresses {
		if ip == "192.168.9.4" {
			t.Fatal("Local IP must not be scanned")
		}
	}
	if len(neighbors(netip.MustParsePrefix("8.8.8.8/24"))) != 0 {
		t.Fatal("Public addresses must not be scanned")
	}
}

func TestLoopbackSSHIsRejected(t *testing.T) {
	for _, port := range []int{22, 2225, 8085} {
		target := setup{Address: "127.0.0.1", Port: port}
		_, err := target.endpoint()
		if err == nil {
			t.Errorf("Unexpected loopback port accepted: %d", port)
		}
	}
}

func TestBrowserEndpointRejectsForeignOrigin(t *testing.T) {
	a := app{report: report{State: "idle"}}
	handler := a.handler("127.0.0.1:49824", "local-token")
	for _, tc := range []struct {
		host, path, origin string
		want               int
	}{
		{"127.0.0.1:49824", "/local-token/api", "http://127.0.0.1:49824", 200},
		{"127.0.0.1:49824", "/local-token/api", "https://other.invalid", 403},
		{"other.invalid", "/local-token/api", "http://other.invalid", 404},
		{"127.0.0.1:49824", "/wrong-token/api", "http://127.0.0.1:49824", 404},
	} {
		req := httptest.NewRequest(http.MethodPost, tc.path, strings.NewReader(`{"action":"status"}`))
		req.Host = tc.host
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Origin", tc.origin)
		got := httptest.NewRecorder()
		handler.ServeHTTP(got, req)
		if got.Code != tc.want {
			t.Errorf("%+v: status %d, want %d", tc, got.Code, tc.want)
		}
	}
}

func TestSSHPasswordIsSentOnlyToTrustedHost(t *testing.T) {
	_, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := ssh.NewSignerFromKey(private)
	if err != nil {
		t.Fatal(err)
	}
	var attempts atomic.Int32
	password := "test-ssh-password"
	server := &ssh.ServerConfig{
		PasswordCallback: func(conn ssh.ConnMetadata, pass []byte) (*ssh.Permissions, error) {
			attempts.Add(1)
			if conn.User() != "pi" || string(pass) != password {
				return nil, ssh.ErrNoAuth
			}
			return nil, nil
		},
	}
	server.AddHostKey(signer)
	socket, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer socket.Close()
	go func() {
		for {
			raw, err := socket.Accept()
			if err != nil {
				return
			}
			go func() {
				defer raw.Close()
				conn, _, _, err := ssh.NewServerConn(raw, server)
				if err == nil {
					defer conn.Close()
					_ = conn.Wait()
				}
			}()
		}
	}()
	endpoint := socket.Addr().String()
	pin, kind, err := observedKey(endpoint)
	if err != nil || pin != ssh.FingerprintSHA256(signer.PublicKey()) || attempts.Load() != 0 {
		t.Fatalf("Probe failed or performed authentication: %v", err)
	}
	if kind != ssh.KeyAlgoED25519 {
		t.Fatalf("Unexpected key type: %s", kind)
	}
	job := request{Auth: "password", SSHPassword: password}
	auth, _, err := job.authentication()
	if err != nil {
		t.Fatal(err)
	}
	for _, candidate := range []string{"SHA256:unexpected", pin} {
		client, err := openSSH(context.Background(), endpoint, &ssh.ClientConfig{
			User: "pi", Auth: []ssh.AuthMethod{auth}, HostKeyCallback: pinCallback(candidate),
		})
		if candidate != pin {
			if err == nil || attempts.Load() != 0 {
				t.Fatal("Password reached an untrusted server")
			}
			continue
		}
		if err != nil {
			t.Fatal(err)
		}
		client.Close()
	}
	if attempts.Load() != 1 {
		t.Fatalf("Password was tried %d times", attempts.Load())
	}
}

func TestSavedPinCannotBeSilentlyReplaced(t *testing.T) {
	a := app{pinDir: t.TempDir()}
	endpoint := "192.168.1.10:22"
	if err := a.checkPin(endpoint, "first", "first", true); err != nil {
		t.Fatal(err)
	}
	if err := a.checkPin(endpoint, "changed", "changed", true); err == nil || a.savedPin(endpoint) != "first" {
		t.Fatal("Trusted key was replaced")
	}
}

func TestRecoveryRequiresMatchingOrderedEvents(t *testing.T) {
	a := app{}
	check := recoveryEvents{run: "test", action: "uninstall"}
	check.accept(`{"run":"test","action":"uninstall","status":"preview","plan":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","changes":[]}`, &a)
	stamp, err := check.finish("check")
	if err != nil || len(stamp) != 64 {
		t.Fatal("Valid preview rejected")
	}
	wrong := recoveryEvents{run: "test", action: "uninstall"}
	wrong.accept(`{"run":"test","action":"uninstall","status":"verified","step":9}`, &a)
	if _, err := wrong.finish("install"); err == nil {
		t.Fatal("Skipped recovery stages accepted")
	}
	foreign := recoveryEvents{run: "test", action: "uninstall"}
	foreign.accept(`{"run":"other","action":"uninstall","status":"unchanged"}`, &a)
	if _, err := foreign.finish("check"); err == nil {
		t.Fatal("A different run was accepted")
	}
}

func TestInstallerRequiresRecoveryOperation(t *testing.T) {
	job := request{setup: setup{Languages: "en"}}
	if job.validate() == nil {
		t.Fatal("Operation without recovery was accepted")
	}
	for _, action := range []string{"install", "update", "uninstall", "rollback", "recover"} {
		job.Recovery = action
		if err := job.validate(); err != nil {
			t.Errorf("Managed operation %s rejected: %v", action, err)
		}
	}
}

func TestPreviewProgressDoesNotCountAsInstalled(t *testing.T) {
	a := app{report: report{State: "running", Action: "check"}}
	events := recoveryEvents{run: "test", action: "install", phase: "check"}
	events.accept(`{"run":"test","action":"install","status":"preview-progress","step":4,"label":"Preparing dependencies"}`, &a)
	if a.current().Step != 4 || events.step != 0 {
		t.Fatal("Preview chevrons must advance independently of commit verification")
	}
	events.accept(`{"run":"test","action":"install","status":"preview","plan":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}`, &a)
	if _, err := events.finish("check"); err != nil {
		t.Fatal(err)
	}
	if _, err := events.finish("install"); err == nil {
		t.Fatal("A preview was accepted as an installed gate")
	}
}

func TestSubprogressResetsWhenChevronAdvances(t *testing.T) {
	a := app{report: report{State: "running", Step: 4}}
	events := recoveryEvents{run: "test", action: "install", phase: "check"}
	events.accept(`{"run":"test","action":"install","status":"subprogress","step":4,"percent":60}`, &a)
	if got := a.current().Substep; got == nil || *got != 60 {
		t.Fatal("Expected 60 percent of the active step")
	}
	a.step(5)
	events.accept(`{"run":"test","action":"install","status":"subprogress","step":4,"percent":90}`, &a)
	if a.current().Substep != nil {
		t.Fatal("An old step must not affect the new chevron")
	}
}

func TestSudoPasswordDefaultsToSSHPassword(t *testing.T) {
	for _, tc := range []struct{ auth, ssh, sudo, want string }{
		{"password", "ssh-secret", "", "ssh-secret"},
		{"password", "ssh-secret", "different", "different"},
		{"key", "", "", ""},
		{"key", "", "sudo-secret", "sudo-secret"},
		{"agent", "", "", ""},
	} {
		job := request{setup: setup{Recovery: "install", Languages: "en"}, Auth: tc.auth, SSHPassword: tc.ssh, SudoPassword: tc.sudo}
		if err := job.validate(); err != nil || job.SudoPassword != tc.want {
			t.Errorf("Unexpected sudo credential for authentication type %s", tc.auth)
		}
	}
}
