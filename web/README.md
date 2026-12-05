# Community message website

The reference PHP sender displays enabled, recently seen gates after login. The web host stores the queue and coordinates a single dispatcher. The Pi bridge still performs the physical dial and playback for its own gate.

## Setup

Upload `index.php` and `messages.css` to an HTTPS directory on a PHP 7.4+ host. Set the PHP environment variable `STARGATE_MESSAGE_DATA` to a directory outside the web root, writable by PHP and inaccessible over HTTP. The default derives a sibling private directory four levels above the form folder, as used in a shared-hosting layout. If that path does not match your host, always set the environment variable.

Place a `config.json` in that private directory. Use distinct random secrets for the shared web login and each gate. Store SHA-256 digests in the file. Give each operator only their own original bridge secret. Generate a secret with `openssl rand -hex 32`. To get its digest without an added newline, run `printf '%s' "$secret" | openssl dgst -sha256`.

```json
{
  "sender_hash": "<SHA-256 of the web form access code>",
  "bridge_hash": "<SHA-256 of the home gate bridge key>",
  "home_name": "Home Stargate",
  "home_relay": true,
  "home_send": true,
  "home_sender_hash": "<SHA-256 of the home gate sending code>",
  "gates": {
    "backup-gate": {
      "name": "Backup Stargate",
      "bridge_hash": "<SHA-256 of the backup gate bridge key>",
      "enabled": true,
      "relay": true,
      "priority": 2,
      "send": true,
      "sender_hash": "<SHA-256 of the backup gate sending code>"
    }
  }
}
```

The home gate has priority 1. Lower priority numbers sort first among remaining candidates, with the slug breaking ties. Set `relay` to `false` to keep a gate available as a destination only. Set `enabled` to `false` to revoke an extra gate's web access. To replace the home gate's key, change `bridge_hash` and update its bridge configuration.

For each operator, share the web form address for **Spoken Messages URL**, the full index.php address for STARGATE_MESSENGER_URL, their individual original bridge key for STARGATE_MESSENGER_TOKEN, and their distinct sending code for the browser form. An operator can download and unpack the add-on ZIP without a GitHub account or a fork.

The shared sender_hash grants anonymous web-form sending. For a closed site with only named senders, use a random shared-form value you never distribute. Gate sending codes must be distinct from all bridge keys and the shared code. Only gates with send enabled and fresh presence can sign in as themselves. The queue derives the sender from the server session and ignores any client-supplied identity.

A trusted local frontend can optionally request POST ?bridge=launch with the gate's X-Stargate-Key. It returns a short-lived single-use ticket. After validating the LAN user and the same-origin request, the local frontend submits it to the community form as action=gate_login and ticket=… in a POST. Keep the bridge key on the server and never send it to the browser. The stock add-on can use the individual sending code without such a gateway.

The website stores waiting text in its private queue. It removes the text after claim or expiry, and keeps only job status temporarily. Keep the form and bridge secrets outside your source repository.

## Verification

Run the PHP test from the repository root with `python3 tests/test_web_routing.py`. It simulates an active dispatcher, an expired lease, backup takeover, the original dispatcher's return, and separate destination authorization. It does not dial a real gate.
