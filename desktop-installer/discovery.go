package main

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"sort"
	"strconv"
	"sync"
	"time"
)

type gate struct {
	Address string `json:"address"`
	Port    int    `json:"port"`
	Name    string `json:"name"`
}

const statusPath = "/stargate/get/dialing_status"

func neighbors(prefix netip.Prefix) []string {
	address := prefix.Addr()
	if !address.Is4() || !address.IsPrivate() || prefix.Bits() >= 31 {
		return nil
	}
	if prefix.Bits() < 24 {
		// Na větší síti se podíváme jen do stejného /24 jako tento počítač.
		prefix = netip.PrefixFrom(address, 24)
	}
	first := binary.BigEndian.Uint32(prefix.Masked().Addr().AsSlice())
	count := uint32(1) << (32 - prefix.Bits())
	targets := make([]string, 0, count-2)
	for host := first + 1; host < first+count-1; host++ {
		var raw [4]byte
		binary.BigEndian.PutUint32(raw[:], host)
		ip := netip.AddrFrom4(raw)
		if ip != address {
			targets = append(targets, ip.String())
		}
	}
	return targets
}

func lanTargets() []gate {
	interfaces, _ := net.Interfaces()
	targets := []gate{}
	seen := map[string]bool{}
	for _, iface := range interfaces {
		if iface.Flags&net.FlagUp == 0 || iface.Flags&net.FlagLoopback != 0 ||
			iface.Flags&net.FlagPointToPoint != 0 {
			continue
		}
		addresses, _ := iface.Addrs()
		for _, address := range addresses {
			prefix, err := netip.ParsePrefix(address.String())
			if err != nil {
				continue
			}
			for _, ip := range neighbors(prefix) {
				if !seen[ip] && len(targets) < 1024 {
					targets = append(targets, gate{Address: ip, Port: 22})
					seen[ip] = true
				}
			}
		}
	}
	return targets
}

func discover(ctx context.Context) []gate {
	targets := lanTargets()
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	client := &http.Client{Timeout: 850 * time.Millisecond,
		Transport:     &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return errors.New("redirect") }}
	defer client.CloseIdleConnections()

	// Fronta nese jen sousedy z místních rozhraní. Omezený počet gorutin
	// se ptá na stav SG1; vyhledávání se k bráně nepřihlašuje přes SSH.
	work := make(chan gate, len(targets))
	for _, target := range targets {
		work <- target
	}
	close(work)
	var workers sync.WaitGroup
	var mu sync.Mutex
	found := []gate{}
	for range min(len(targets), 48) {
		workers.Go(func() {
			for target := range work {
				if ctx.Err() != nil {
					return
				}
				if name := probeGate(ctx, client, target); name != "" {
					target.Name = name
					mu.Lock()
					found = append(found, target)
					mu.Unlock()
				}
			}
		})
	}
	workers.Wait()
	sort.Slice(found, func(i, j int) bool { return found[i].Address < found[j].Address })
	return found
}

func probeGate(ctx context.Context, client *http.Client, target gate) string {
	port := 80
	url := "http://" + net.JoinHostPort(target.Address, strconv.Itoa(port)) + statusPath
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return ""
	}
	resp, err := client.Do(req)
	if err != nil {
		return ""
	}
	defer resp.Body.Close()
	var status struct {
		Name string `json:"gate_name"`
		Addr []int  `json:"local_address"`
		Open *bool  `json:"wormhole_active"`
	}
	if resp.StatusCode == http.StatusOK && json.NewDecoder(io.LimitReader(resp.Body, 32768)).Decode(&status) == nil &&
		status.Open != nil && status.Addr != nil {
		return status.Name
	}
	return ""
}
