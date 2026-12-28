# SG1 Spoken Messages · Mluvící brána

## Spoken Messages in Retro

Write a message directly inside the Stargate ring, choose the recipient, playback language and translator, then use the illuminated DHD center button to send.

![Spoken Messages composer inside the Retro gate ring](docs/screenshots/retro-compose.png)

*Example message shown in the public Retro interface using demonstration data.*

## Desktop installer 1.15 beta (build 28)

Download the standalone installer for macOS Universal, Windows x64 or Windows ARM64 from the [1.15 beta release](https://github.com/bagrcoufal/SG1-Spoken-Messages/releases/tag/desktop-1.15-beta). It discovers SG1 gates on the LAN, connects via SSH and supports installation preview, updates, rollback, recovery and uninstall. Optional Retro integration is included. Mac and Windows users do not need PHP, Python or Git on their computer.

This version adds automatic registration through the HTTPS relay, with gate verification over Subspace on port 3838. You can see the registration status in Spoken Messages settings. Existing pairings remain valid, and manual invitations are available as a fallback. First-time automatic registration on an independent physical FAN gate still needs testing. See the [installer guide](desktop-installer/README.md) and the [source for this release](https://github.com/bagrcoufal/SG1-Spoken-Messages/tree/desktop-1.15-beta).

![Desktop installer with voice selection and verified operation preview](docs/screenshots/installer-preview.png)

*Example gate and operation preview from 1.0 beta (build 22). See the [installer guide](desktop-installer/README.md) for a progress screenshot and setup instructions.*

**Opt-in beta testing.** Installation and reinstallation were verified against clean files from the official SG1 v4.0.0a23 image. Two physical Milky Way FAN gates running customized SG1 v4 also passed the receiver reboot check and exchanged messages. The beta is open to community testing. See [test status](#test-status) and the [beta checklist](BETA-CHECK.md).

Adds spoken text messages and a local message inbox to the original **SG1 v4 Milky Way** software. It adds a **Spoken Messages Enabled** switch in **Admin → Configuration → Spoken Messages**. The switch is **off by default**. Save with **Save Spoken Messages settings**. Switching it off rejects new messages and stops live message playback. Stored messages remain available in the inbox. The normal incoming-call sequence controls the gate's lights and sound.

## Installation

The overlay targets the [original SG1 v4 software](https://github.com/jonnerd154/StargateProject-software), tested locally at commit `7307664670a2f60c158b583a0abc5b922fb549ff`. It adds message handling to the Subspace server, a local inbox to the web interface, and a dedicated Spoken Messages settings section. The installer saves backups under `backups/spoken-messages/` in the SG1 directory and checks for supported insertion points before changing files.

Download **Code → Download ZIP** from GitHub and extract it, or clone the repository. Open a shell in the extracted folder. On Raspberry Pi OS:

```sh
sudo apt install python3-venv espeak-ng alsa-utils
sudo python3 install.py --target /home/pi/sg1_v4
sudo systemctl restart stargate.service
```

To upgrade from an earlier version, download the latest files, run the same installer again and restart SG1. Include `--community-bridge` again if you use the community bridge. Existing settings, voice files, and inbox messages are preserved.

The verified stock baseline is **SG1 v4.0.0a23**. The full installer stops when it detects conflicting local changes, including a customized `classes/dhd_mailbox.py`. If it reports a conflict, keep the existing integration and review the reported file before retrying.

Keep **Audio Enable** and **Dialing Incoming Allowed** enabled. In a terminal, the installer lists the available catalogue voices and asks which language codes to download. Press Enter to select **English** (the default), enter a comma-separated selection such as `cs,en`, or type `none` to skip voice downloads. Unattended installs also default to English. Use `--download-voices cs,en` to select voices explicitly, `--skip-piper` to skip Piper, or `--list-voices` to see the choices. Subsequent installs preserve saved language settings and existing voice files.

The selectable catalogue voices are **Jirka Medium** (Czech), **Kristin Medium** (English), **Lili Medium** (Slovak), **Thorsten Medium** (German), **SIWIS Medium** (French), and **Darkman Medium** (Polish). The receiver and portal also support Dutch (`nl`) and Swedish (`sv`). With Piper installed, only languages with complete local Piper models are offered. The settings show the preferred model and synthesis engine. An eSpeak NG-only setup offers its available voice languages. All synthesis runs locally on the receiving gate.

The installer fetches the models from the pinned Piper voice catalogue and saves their model cards locally. The cards list CC0 for [Lili](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/sk/sk_SK/lili/medium/MODEL_CARD), [Thorsten](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/de/de_DE/thorsten/medium/MODEL_CARD), and [Darkman](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/pl/pl_PL/darkman/medium/MODEL_CARD), and CC BY 4.0 for [SIWIS](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/fr/fr_FR/siwis/medium/MODEL_CARD).

The portal offers the languages advertised by the selected recipient. Older gates that do not send a capability list retain the English/Czech options. An explicit empty list means no voice is available. To disable a language on your receiving gate, open **Admin → Configuration → Spoken Messages → Incoming message languages**, set the language to **False**, and save. With Piper installed, only languages with an installed Piper voice appear. eSpeak NG remains a fallback for synthesis in those languages. A disabled language is removed from the next presence update and new messages in that language are rejected by the receiver. The installed models and inbox are retained. The portal checks the selected language again when it queues the message. The receiver speaks the exact text sent by the sender.

For compatible composer adapters, authenticated `?bridge=recipients` returns a `languages` array per recipient alongside `id`, `label`, and `busy`. The bridge includes its local capabilities in the `languages` array on `?bridge=dispatch`. A portal deployed from this repo must also publish `web/spoken-language-picker.js` alongside `index.php`.

The voices work with Piper 1.8 on 64-bit Raspberry Pi OS. If Piper cannot be installed or a model cannot synthesize a message, the add-on can use eSpeak NG. To skip the Piper installation and downloads, pass `--skip-piper`. This preserves any Piper voices already installed.

### Voice licensing and optional local voices

- **Jirka Medium** uses the [OHF Voice dataset](https://github.com/OHF-Voice/voice-datasets) under CC0 and the Hi-Fi TTS reader 92 base (Cori Samuel). The [Hi-Fi TTS dataset](https://www.openslr.org/109/) is CC BY 4.0. [Jirka model card](https://huggingface.co/rhasspy/piper-voices/raw/0e65c26a78e9a841beb05f417d0240aca74d38cb/cs/cs_CZ/jirka/medium/MODEL_CARD)
- **Kristin Medium** was trained by Bryce Beattie from public-domain LibriVox recordings. [Kristin model card](https://huggingface.co/rhasspy/piper-voices/raw/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/kristin/medium/MODEL_CARD)

For a local installation under the applicable terms, the installer also accepts **Kasandra Medium**, **Lessac Medium**, **Pim Medium** (Dutch), and **NST Medium** (Swedish). Put their .onnx and .onnx.json files in a directory and run `sudo python3 install.py --target /home/pi/sg1_v4 --piper-voices /path/to/voices`. Keep each model card beside its files. The installer accepts a separate folder named after each model, or flat files with the model card named NAME.MODEL_CARD. Locally provided Kasandra and Lessac take precedence for Czech and English respectively. [Piper voice licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)

Spoken Messages is enabled on a new installation. Check the web configuration, then run one local test from the Raspberry Pi:

```sh
printf '%s\n' 'Hello from the Stargate.' | python3 bridge.py --local --lang en
```

### Where to send a message

Open **Admin → Configuration** in the original SG1 web interface. Under **Spoken Messages**, enable the add-on and save. After pairing, **Send a message** opens the portal, signs in as your gate, and shows the available recipients. Gates enabled for speech and seen by the website recently appear by name. An occupied gate is marked **Busy**.

The form shows **Signed in from …** based on the verified sending gate. Choose a destination, enter the message and select the spoken language. The interface follows the browser's English or Czech preference and can be changed independently of the spoken language. **Spoken Messages URL** is an optional matching check for the community form. Leave it blank to use the paired queue's form. The receive-side key stays on the Raspberry Pi; the browser receives a one-time ticket. The configuration page can open this form independently of Retro. **Back to settings** returns to the gate used to sign in. For direct portal visits, the fallback is `http://stargate.local/config.htm`; a hosted portal can set `STARGATE_SETTINGS_ORIGIN` to an alternate origin.

## Message inbox

Open **Admin → Configuration → Message inbox**. The Czech label is **Záznamník zpráv**. The list shows the sender, arrival time, and spoken language.

- Each valid message is saved when its incoming wormhole opens, before the gate attempts live playback. Messages are limited to **300 characters**. Live playback leaves the stored copy available to collect later.
- **Play** reads the message through the gate speaker while the gate is idle. After playback completes, the message is deleted by default. With local history enabled, it stays and is marked heard. An incoming call, outgoing dialing, or a playback failure leaves it in the inbox. **Delete** removes a message manually.
- Enable **Keep local conversation history** in the separate **Spoken Messages** section of Configuration. This is enabled by default for a new inbox. Existing preferences are preserved. Disabling it hides Conversations and Sent, stops saving new sent copies, and restores delete-after-play in the inbox. Existing sent history remains on the Raspberry Pi if you enable the feature again.
- **Conversations** groups received and locally sent messages by community gate ID. Choose a folder to see both directions in time order. Entries without a known peer stay separate.
- **Sent** lists local Retro compose attempts with their last observed status. Refresh reloads history. The bridge stores the transmitted text in /var/lib/sg1-spoken-messages/sent.sqlite3 until manual deletion. Hosted sends are excluded.
- The inbox persists across restarts. It stores text and metadata locally in `.spoken-messages-inbox/inbox.sqlite3` inside the SG1 installation directory, outside the web root. There is no message-count limit or age-based expiry. Delete removes local copies. No audio recording is stored.
- The inbox works without the community bridge. Open it from the gate's local web interface. By default, access is limited to the Pi's private LAN and detected local web origins. If you use a custom hostname, HTTPS, or a nonstandard port, configure `SG1_LOCAL_ORIGIN` and `SG1_LOCAL_NETWORKS` in the **SG1 service** environment. The community bridge has its own environment for browser sign-in.

The sender's **Accepted** result confirms storage on a mailbox-enabled destination. Playback can be interrupted or delayed until the recipient opens the inbox.

## Physical DHD notification

On a DHDv2, the center button lights up when the gate is idle and the inbox contains unheard messages. Each press plays the oldest unheard message through the gate speaker. Successful playback marks the message as heard and keeps it in the inbox. Failed or interrupted playback leaves it unheard. The light turns off when no unheard messages remain. Presses during playback do not queue another message, and dialing or an active connection takes precedence.

In **Admin → Configuration**, enable `audio_spoken_messages_dhd_all` to keep the light on while any messages are stored and cycle through them with the center button. The default is off. Both modes use the same selection for the light and button. Existing messages are initially marked unheard when the database is upgraded. Retro playback also marks a message heard after successful playback. Full inbox playback keeps messages and marks them heard when history is enabled. If Lamp Mode is active, the same press turns off the lamp while collecting a message. The triple-press lamp shortcut is available when the inbox is empty.

Update with the regular installer and restart SG1. DHD notification uses the local inbox and works without the community bridge.

## Retro Home

Matelv developed this feature on Highlander. The main Retro dialing page shows the latest pending message in the ring while the gate is idle. **Play** in the ring reads it and keeps it in the inbox. **Dismiss** hides the preview in that browser. **Play** in the full inbox removes the message after successful playback when conversation history is off.

**Mute until morning** saves incoming community messages without the cue, automatic speech, or the simulated incoming wormhole. Quiet mode persists across restarts and expires at 07:00 in the gate’s local time. Real gate calls continue to work normally. The setting controls incoming messages only. The gate can still play a message on request if its speaker is enabled.

Update the backend and community bridge first. Then install the optional panel and refresh Retro.

```sh
python3 retro_home.py --target /home/pi/sg1_v4
```

The installer supports the six- and nine-symbol Retro pages, checks the relevant insertion points and backs up the edited pages and dial script under `backups/spoken-messages-retro-home/`. To remove the panel, restore those three files from that backup and then delete `web/retro/js/home-messages.js` and `web/retro/css/home-messages.css`. The standard add-on uninstall and the Retro panel backup are separate. Remove the panel first if removing both.

**Send a message** opens the existing community sender and signs in as the gate. First-time pairing is available under **Admin → Configuration**. The version installed on Jan's gate uses its existing community sender and leaves the DHD center button in charge of normal dialing and disconnecting.

### Matelv's Highlander prototype

Matelv contributed Conversations and local Sent history, the Retro layout, in-ring message preview, non-deleting playback, quiet mode, and an inline composer with draft preservation and the onscreen center button labelled **Send** during composition. The layout now follows the rendered ring when Fill Screen changes, including when the browser viewport resizes. The toolbar sits above the outer ring with a 27-pixel gap, clamped to the viewport edge. The optional Chrome regression test runs with `python3 -m unittest discover -s tests -p test_retro_layout.py`. His original Retro patch and frontend are preserved in [`retro-home/`](retro-home). The inline composer opens within the Retro ring. Select a recipient, language and optional translator and press the on-screen centre button to send. Reply opens the composer for the sender when available. The gate-local bridge authenticates recipient lookup, translation and delivery using the shared community relay. Drafts are preserved when delivery is unconfirmed or the gate becomes busy. The community portal remains accessible from the original Configuration page.


### Optional translation in Retro

After updating the community bridge and installing the Retro panel, use **Compose locally**. Choose a recipient and playback language, enter the message in the single text box, and select a translator. Translation runs when you press **Send**. **Do not translate** is the default and sends your text directly. A failed or overlong translation leaves the draft in place. The hosted form still supports sending without translation.

- **GPT (online)** uses your own OpenAI API key. Edit the receiver service with `sudo systemctl edit sg1-spoken-messages.service` and add a `[Service]` section containing `LoadCredential=sg1-openai:/etc/sg1-openai.key`. Put your key in that file and restrict it to root (mode `0600`). Restart the receiver service. Your gate sends the draft to OpenAI only when you choose GPT and press Send. Set `SG1_TRANSLATION_MODEL` in the receiver environment to override the default `gpt-5.4-mini`.
- **OPUS-MT (offline)** is optional during community bridge installation. For each selected non-English voice, the installer offers both translation directions with English. For example, `--community-bridge --download-voices en,de,fr --download-opus` installs English ↔ German and English ↔ French. Selecting English alone adds no models. Each source archive is roughly a few hundred MB and is downloaded and converted one at a time. Installed models are reused on upgrades.
- When you use OPUS-MT in Retro, choose the language you wrote in. The playback language is the target. Retro offers only installed directions accepted by the recipient. Choose **Do not translate** if the message is already in the playback language.

Operators can also supply [CTranslate2-converted OPUS-MT models](https://opennmt.net/CTranslate2/guides/opus_mt.html) manually. Set `SG1_OPUS_DIR` to a directory readable by the receiver and place each direction in a folder named, for example, `en-de/`. Each folder needs `model.bin`, `config.json`, `source.spm`, and `target.spm`. The same root directory needs a `.venv/` with `ctranslate2` and `sentencepiece`. Previous Czech → English installs in `model/` are still recognized. Restart the receiver after changes.

## Optional HTTPS queue

After pairing, **every gate can both send and receive**. Download and unpack the add-on ZIP or clone this repository. On Raspberry Pi OS with the standard SG1 service and user, run:

```sh
sudo python3 install.py --target /home/pi/sg1_v4 --community-bridge
sudo systemctl restart stargate.service
```

Open **Admin → Configuration**, enable **Spoken Messages Enabled**, and click **Submit**. A registered Milky Way FAN gate on Subspace is enrolled automatically in the default community. The bridge connects to the Subspace verification service, which checks its source IP against the official FAN registry. The website issues a short-lived invitation bound to that gate and its new bridge key. The bridge redeems it in the background.

**Send a message** signs in as your gate. If registration is still pending, the settings page reports its status when you click the button. An unreachable verification server, unavailable FAN registry, unverified gate, existing registration, and unavailable website have separate messages. The bridge retries once a minute while the feature is enabled. You can also use an administrator-issued invitation from the same screen. Existing bridge keys and manually paired registrations continue to work if the verifier is offline. An available gate appears in the recipient list after its first heartbeat.

For another closed community, pass its direct HTTPS API URL after `--community-bridge` and use an invitation issued by its administrator. If you access the local configuration using a custom hostname, HTTPS, or a nonstandard port, set the exact `SG1_LOCAL_ORIGIN` and authorized `SG1_LOCAL_NETWORKS` in `/etc/sg1-spoken-messages.env`, then restart the bridge. The default detects a private LAN address and the Pi's `.local` hostname at startup. For accounts other than `pi`, adjust the bridge service user and group.

The standard receiver starts after `network-online.target` and waits for SG1 to respond. Upgrades keep local edits to the receiver's systemd unit and `/opt/sg1-spoken-messages/bridge.py`, including a custom VPN transport. The installer reports when it keeps a local file. If you maintain a custom receiver, review changes to the packaged bridge before merging them into your copy. For a service that must wait for a VPN, put that dependency in a systemd drop-in for `sg1-spoken-messages.service`, using your actual VPN unit name in `Wants=` and `After=`.

### Alarm and caller name

When a web message is ready, the destination creates a local incoming wormhole to play it. To play an alarm as dialing begins, set SG1_MESSAGE_ALARM to a local WAV file. The bridge plays up to its first two seconds. One option is sg1-alarm.wav from [Matelv's Alarm Clock add-on](https://github.com/matelv-x/Alarm-Clock). The clip is separate from this add-on. If the alarm cannot play, the text is still delivered. For a Bluetooth speaker served by a user-level PulseAudio instance, set XDG_RUNTIME_DIR and PULSE_SERVER for that user in the bridge environment file if the system service cannot open the default ALSA output.

When the sender was signed in as a gate, the website attaches its registered ID and display name. The destination shows that name in its incoming-call display and logs the sender and delivery outcome. The log does not contain the message text. A shared-form login is shown as **Web form**. Direct Subspace calls continue to use their ordinary caller identification.

A reference PHP queue and form are included in [`web/`](web/README.md). The bridge reports its status every few seconds, including while its gate is busy. Turning off Spoken Messages removes the gate from the recipient list and makes it ineligible to relay. A disconnected gate goes stale automatically.

### One dispatcher, several backups

The shared site stores the front-end queue and gives one eligible gate a **12-second lease**. The leased gate renews it as it reports its status and releases pending messages for collection by their individual destinations. A backup can take over after the lease expires or the active gate disables speech. Priorities break ties among reachable gates. A returning preferred gate waits for a handover instead of interrupting the current dispatcher.

The site uses a single locked transaction for lease checks, release and claim. A claimed message is never requeued automatically, so a failed handover can leave a message unconfirmed without asking the target to speak it twice. The shared website is still needed for the queue and lease. Gates can continue running their normal SG1 features if the website is offline.

| POST query | Request JSON, with `X-Stargate-Key` | Response JSON |
|---|---|---|
| `?bridge=dispatch` | `{"state":"idle"}` or `busy`, `disabled`, `offline` | `{"relaying":true,"released":1}` |
| `?bridge=claim` | `{}` | `{"job":null}` or `{"job":{"id":"32 lowercase hex characters","text":"Hello","lang":"en","sender":{"id":"home","name":"Home Stargate"}}}` |
| `?bridge=finish` | `{"id":"…","outcome":"accepted"}` or `failed` | `{"updated":true}` |

The `lang` field is optional. The default community automatically pairs eligible FAN gates once the bridge is installed and Spoken Messages is enabled. Other communities continue to use administrator-issued invitations. The speech interface on the Raspberry Pi accepts only IPv4 loopback commands. The community queue uses outbound HTTPS. Automatic enrollment also needs a working route to the verifier over Subspace.

## Removal

Stop the bridge service first if you enabled it, then run:

```sh
sudo systemctl disable --now sg1-spoken-messages.service
sudo python3 install.py --target /home/pi/sg1_v4 --remove
sudo systemctl restart stargate.service
```

Removal leaves the local inbox file in place, so reinstalling the add-on can recover pending messages. Use **Delete** in the inbox before removal if you want to clear it.

## Test status

- **Clean SG1 v4 checkout on Raspberry Pi** — the installer downloaded and installed two Piper voices. Jirka Medium generated Czech speech and Kristin Medium generated English speech. The generated WAV files were verified without playing them on a physical stock gate.
- **Official SG1 v4.0.0a23 image files** — Matelv tested installation and reinstallation offline against clean files extracted from the image. All 28 automated tests passed. This check covered the installer and files.
- **Physical test on our customized SG1 v4 gate, December 5, 2026** — we sent two messages through the web form to our own gate. Czech used Jirka Medium and English used Kristin Medium. The gate opened an incoming wormhole for each message. The listener confirmed hearing the SG1 alarm and both spoken messages.
- **Message inbox** — automated checks cover storage across restarts, saving before live speech, heard-state tracking, deletion from the full inbox after complete playback, retention when interrupted, and local browser authorization. The inbox page is deployed on our customized gate. Playback from the public add-on on a physical stock gate still needs testing.
- **Two physical FAN gates, December 2026** — Ankh Nefer Chaapa’ai and Highlander passed the receiver check after a full reboot and the relay confirmed message delivery both ways. Highlander also confirmed audible English playback using Lessac during testing. The full installer detected Highlander’s custom DHD file and stopped. Matelv tested the updated bridge separately, retaining the existing gate-side changes and VPN binding.
- **Upgrade regression tests** — the installer test suite covers upgrading the stock receiver and preserving a locally configured systemd unit, VPN-bound bridge, environment file, and drop-in.
- **Community beta** — available for opt-in testing. The verified stock baseline is SG1 v4.0.0a23. Community feedback will help validate more gate configurations.

## Community beta testing

SG1 Spoken Messages is available for opt-in beta testing. To try it on your gate, follow the [beta checklist](BETA-CHECK.md). If you have a DHDv2, also check the waiting-message light and playback from the center button. Feedback and suggestions are welcome. Please share your SG1 version, DHD model, and which steps passed. Keep passwords and bridge keys out of public issues.

Based on the original Stargate Project SG1 software by Kristian Tysse and its upstream contributors. Distributed under GPL-3.0.
