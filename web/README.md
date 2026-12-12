# Community message website

The reference PHP sender displays enabled, recently seen gates after login. The web host stores the queue and coordinates a single dispatcher. The Pi bridge performs the physical dial for its own gate. With the latest add-on, the gate saves the message in its local inbox before attempting live playback. The website has no access to that inbox.

## Setup

Upload `index.php`, `portal_pairing.php`, `portal_locale.php`, and `messages.css` to an HTTPS directory on a PHP 7.4+ host. Set the PHP environment variable `STARGATE_MESSAGE_DATA` to a directory outside the web root, writable by PHP and inaccessible over HTTP. The default derives a sibling private directory four levels above the form folder, as used in a shared-hosting layout. If that path does not match your host, always set the environment variable.

Place a `config.json` in that private directory. Use distinct random secrets for the shared web login and each gate. Store SHA-256 digests in the file. Give each operator only their own original bridge secret. Generate a secret with `openssl rand -hex 32`. To get its digest without an added newline, run `printf '%s' "$secret" | openssl dgst -sha256`.

```json
{
  "sender_hash": "<SHA-256 of the web form access code>",
  "bridge_hash": "<SHA-256 of the home gate bridge key>",
  "pairing_admin_hash": "<SHA-256 of a separate administrator key>",
  "home_name": "Home Stargate",
  "home_address": [1, 2, 3, 4, 5, 6],
  "home_relay": true,
  "home_send": true,
  "gates": {
    "backup-gate": {
      "name": "Backup Stargate",
      "bridge_hash": "<SHA-256 of the backup gate bridge key>",
      "enabled": true,
      "relay": true,
      "priority": 2,
      "send": true
    }
  }
}
```

The home gate has priority 1. Lower priority numbers sort first among remaining candidates, with the slug breaking ties. Set `relay` to `false` to keep a gate available as a destination only. Set `enabled` to `false` to revoke an extra gate's web access. To replace the home gate's key, change `bridge_hash` and update its bridge configuration.

To enable manual invitations, generate a separate administrator key and add its hash as `pairing_admin_hash`. Keep the original in a private file readable only by the administrator. From the repository directory, run:

```sh
python3 invite.py --url https://example.com/stargate/messages/index.php --key-file /private/pairing-key issue --address 7 8 9 10 11 12
```

Share the resulting invitation privately with the verified operator. It expires in 24 hours and accepts the specified SG1 address once. A retry of the same exchange from the same installation can recover a lost network response. To revoke access, pass `revoke --gate FAN_ID` in place of `issue --address …`. The bridge discovers the local private LAN by default and creates its own secret, which stays on the Raspberry Pi. The site stores just the hash. Existing gate tokens keep working. Manual records can specify an `address` to reserve it against invitation enrollment.

## Automatic enrollment over Subspace

The default community runs `sg1-subspace-verifier.service` on its home gate. A new enabled bridge connects to port 3840 on that gate's Subspace IP. The verifier listens on the WireGuard interface and matches the actual peer IP against the official Milky Way FAN registry. It calls `?pairing=subspace-invite` over HTTPS using the home bridge key. The hosting endpoint issues a ten-minute invitation bound to the registry identity and the new bridge key's hash. Redemption uses the existing endpoint and rejects different names, addresses, or keys. This trust model relies on Subspace enforcing the IP assigned to each peer.

For that service, install `subspace_verify.py`, `subspace_enrollment.py`, and the modules imported by `bridge.py` in `/opt/sg1-subspace-verifier`. The unit reads the home bridge's existing environment file. Set the verifier endpoint and unit environment path to match your deployment if operating your own service. Run `journalctl -u sg1-subspace-verifier` on the verifier and `journalctl -u sg1-spoken-messages` on the enrolling gate for diagnostics. Already paired gates continue to use the queue when the verifier is offline.

After the local origin and client address checks, the bridge requests POST ?bridge=launch with the gate's X-Stargate-Key. The community returns a short-lived single-use ticket. The browser submits it as action=gate_login and ticket=… in a POST. The web session carries the authenticated sending gate. The website ignores any caller identity submitted by the browser with a message. The bridge key stays outside the browser.

The reference site keeps its shared sender_hash login for direct visits. To keep the community gate-only, set a random shared-form value you never distribute. Named sender codes are optional compatibility for older bridges. The current add-on does not require one.

The website stores waiting text in its private dispatch queue. The receiving gate's inbox is a separate local store. It removes the text after claim or expiry, and keeps only job status temporarily. Keep the form and bridge secrets outside your source repository.

## Verification

Run the PHP test from the repository root with `python3 tests/test_web_routing.py`. It simulates an active dispatcher, an expired lease, backup takeover, the original dispatcher's return, and separate destination authorization. It does not dial a real gate.
