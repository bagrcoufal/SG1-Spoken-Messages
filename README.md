# SG1 Spoken Messages · Mluvící brána

**Experimental add-on. Not yet tested on a physical gate running the original SG1 v4 software.** The installer and message flow have been tested locally against a clean upstream checkout with simulated gate state and audio.

Adds text-to-speech over an incoming wormhole to the original **SG1 v4 Milky Way** software. It adds a **Spoken Messages Enabled** switch in **Admin → Configuration → Audio**. The switch is **off by default**. Save the setting with **Submit**. Switching it off rejects new speech requests and stops speech already in progress. The normal incoming-call sequence controls the gate's lights and sound.

## Installation

The overlay targets the [original SG1 v4 software](https://github.com/jonnerd154/StargateProject-software), tested locally at commit `7307664670a2f60c158b583a0abc5b922fb549ff`. It changes the Subspace server and adds a Boolean to the existing Audio settings. The installer saves backups under `backups/spoken-messages/` in the SG1 directory and checks for supported insertion points before changing files.

Download **Code → Download ZIP** from GitHub and extract it, or clone the repository. Open a shell in the extracted folder. On Raspberry Pi OS:

```sh
sudo apt install espeak-ng alsa-utils
sudo python3 install.py --target /home/pi/sg1_v4
sudo systemctl restart stargate.service
```

Keep your gate's existing `Audio Enable` and `Dialing Incoming Allowed` settings enabled if you want to use speech. The voice uses eSpeak NG with the system's default ALSA output. English and Czech are supported. This package does not include the separate Piper voice from the prototype.

Enable Spoken Messages in the web configuration, then run one local test from the Raspberry Pi:

```sh
printf '%s\n' 'Hello from the Stargate.' | python3 bridge.py --local --lang en
```

To open the shared sender from SG1, set **Spoken Messages Url** in the same Audio section to your community form's HTTPS address. Save with **Submit**. When speech is enabled, **Send a message** opens the form in a new tab. Use the community form's own access code. Never enter the gate's bridge token in an SG1 web setting.

The program exits successfully after audio playback finishes. It uses the gate's built-in loopback address, so no remote gate is contacted. Use `--port` if you changed the SG1 Subspace port from 3838.

## Optional HTTPS queue

The companion can poll an authorized queue over HTTPS, and only claims a message when the gate is idle with speech enabled. Configure `STARGATE_MESSENGER_URL` (the full PHP/API endpoint without a query string) and `STARGATE_MESSENGER_TOKEN` (a dedicated key issued by the queue operator) outside Git. Set `SG1_SPEECH_LANG=cs` for Czech by default, or pass `--lang cs`. Start `python3 bridge.py --poll` on the same Pi as SG1.

A reference PHP queue and form are included in [`web/`](web/README.md). The bridge reports its status every few seconds, including while its gate is busy. Turning off Spoken Messages removes the gate from the recipient list and makes it ineligible to relay. A disconnected gate goes stale automatically.

### One dispatcher, several backups

The shared site stores the front-end queue and gives one eligible gate a **12-second lease**. The leased gate renews it as it reports its status and releases pending messages for collection by their individual destinations. A backup can take over after the lease expires or the active gate disables speech. Priorities break ties among reachable gates. A returning preferred gate waits for a handover instead of interrupting the current dispatcher.

The site uses a single locked transaction for lease checks, release and claim. A claimed message is never requeued automatically, so a failed handover can leave a message unconfirmed without asking the target to speak it twice. The shared website is still needed for the queue and lease. Gates can continue running their normal SG1 features if the website is offline.

| POST query | Request JSON, with `X-Stargate-Key` | Response JSON |
|---|---|---|
| `?bridge=dispatch` | `{"state":"idle"}` or `busy`, `disabled`, `offline` | `{"relaying":true,"released":1}` |
| `?bridge=claim` | `{}` | `{"job":null}` or `{"job":{"id":"32 lowercase hex characters","text":"Hello","lang":"en"}}` |
| `?bridge=finish` | `{"id":"…","outcome":"accepted"}` or `failed` | `{"updated":true}` |

The `lang` field is optional. Publishing the add-on does not pair any gate. Each gate operator needs a key from the community site administrator. The speech interface on the Raspberry Pi accepts only IPv4 loopback commands. No incoming public port or private-network route is required.

## Removal

Stop the optional polling process first, then run:

```sh
sudo python3 install.py --target /home/pi/sg1_v4 --remove
sudo systemctl restart stargate.service
```

Based on the original Stargate Project SG1 software by Kristian Tysse and its upstream contributors. Distributed under GPL-3.0.
