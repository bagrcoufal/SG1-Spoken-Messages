# SG1 Spoken Messages · Mluvící brána

**Experimental add-on. Not yet tested on a physical gate running the original SG1 v4 software.** The installer and message flow have been tested locally against a clean upstream checkout with simulated gate state and audio.

Adds text-to-speech over an incoming wormhole to the original **SG1 v4 Milky Way** software. It adds a **Spoken Messages Enabled** switch in **Admin → Configuration → Audio**. The switch is **off by default**. Save the setting with **Submit**. Switching it off rejects new speech requests and stops speech already in progress. The normal incoming-call sequence controls the gate's lights and sound.

## Installation

The overlay targets the [original SG1 v4 software](https://github.com/jonnerd154/StargateProject-software), tested locally at commit `7307664670a2f60c158b583a0abc5b922fb549ff`. It changes the Subspace server and adds a Boolean to the existing Audio settings. The installer saves backups under `backups/spoken-messages/` in the SG1 directory and checks for supported insertion points before changing files.

On Raspberry Pi OS:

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

The program exits successfully after audio playback finishes. It uses the gate's built-in loopback address, so no remote gate is contacted. Use `--port` if you changed the SG1 Subspace port from 3838.

## Optional HTTPS queue

The companion can poll an authorized queue over HTTPS, and only claims a message when the gate is idle with speech enabled. Configure `STARGATE_MESSENGER_URL` (the full PHP/API endpoint without a query string) and `STARGATE_MESSENGER_TOKEN` (a dedicated key issued by the queue operator) outside Git. Set `SG1_SPEECH_LANG=cs` for Czech by default, or pass `--lang cs`. Start `python3 bridge.py --poll` on the same Pi as SG1.

A compatible queue accepts these requests using an `X-Stargate-Key` header:

| POST query | Request JSON | Response JSON |
|---|---|---|
| `?bridge=claim` | `{}` | `{"job":null}` or `{"job":{"id":"32 lowercase hex characters","text":"Hello","lang":"en"}}` |
| `?bridge=finish` | `{"id":"…","outcome":"accepted"}` or `failed` | `{"updated":true}` |

The `lang` field is optional. The queue should claim atomically and allow retried acknowledgments without replaying a message. Set the claim timeout to at least 160 seconds. The speech interface accepts commands only from the Raspberry Pi's IPv4 loopback address. No incoming public port or private-network route is required.

Publishing this add-on does not enroll any gate into a web service. A browser sender and multi-gate registration are separate from this repository. Only use a queue you trust to initiate an incoming call and play audio on your gate.

## Removal

Stop the optional polling process first, then run:

```sh
sudo python3 install.py --target /home/pi/sg1_v4 --remove
sudo systemctl restart stargate.service
```

Based on the original Stargate Project SG1 software by Kristian Tysse and its upstream contributors. Distributed under GPL-3.0.
