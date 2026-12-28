# SG1 Spoken Messages Desktop Installer

The current public installer is [1.15 beta (build 28)](https://github.com/bagrcoufal/SG1-Spoken-Messages/releases/tag/desktop-1.15-beta). The [release tag](https://github.com/bagrcoufal/SG1-Spoken-Messages/tree/desktop-1.15-beta) contains the matching source.

Open the app in its own desktop window. Choose English (default), Czech, German or French from the language selector. This affects the installer only. The detailed SSH report retains its original diagnostic text. The interface,
SSH client and add-on archive are built into the app. No PHP, Python or Git
installation is needed on the Mac or Windows PC.

1. Select an SG1 gate found on the LAN or enter its private IPv4 address.
2. Check the SSH host key and compare the fingerprint with the one from the Pi
   before trusting it. A changed key blocks the connection.
3. Sign in as `pi` using your SSH key or password. Use **Choose file…** to
   select an existing private key, or enter its path manually. The SSH password is reused for sudo automatically. Expand the optional sudo password section to override it, or to provide sudo credentials when using a private key. Credentials stay in memory during the session and are cleared when switching gates or closing the app.
4. Click **Check installation**. The app offers Install or Update according to the actual gate state, with Uninstall and Rollback only when available. Interrupted operations offer Recover. Select voices, preview the operation, review
   the complete list of file and service changes, then confirm. The Pi checks
   the reviewed plan again and refuses stale plans or a busy gate.
5. The report stays visible after completion. Use **Quit installer** to close
   the local app after the job ends. The native close button also works; an active job requires confirmation. On macOS choose Force Quit Installer from the application menu or use the system Force Quit dialog. The next launch starts at zero percent; the previous report is available separately.

This preview integrates Matelv's SG1 recovery helper with the
desktop SSH connection. The root-owned recovery journal keeps the first
baseline and one previous generation. Rollback restores the previous
generation; uninstall restores the first baseline and removes verified installer-owned voice files and runtimes. Pre-existing and modified assets are retained. The Keep saved conversations checkbox controls whether the local conversation databases are retained. The deletion and pairing-reset choices return to their safe defaults when the target changes or a confirmed operation finishes. The confirmation summary identifies the authenticated gate and address. Reset portal pairing is optional; it may require a new invitation or registration. Recover handles interrupted transactions and interrupted cleanup.
Managed operations preserve ordinary SG1 configuration values and stop for review if managed code, configuration schema or unit state has drifted.
Existing unmanaged installations cannot be automatically restored to a
baseline the app never recorded. Such installations require a separate migration before automatic changes can be offered.

The installer can integrate the Spoken Messages panel into an existing compatible Retro installation or optionally install the bundled GPL-3.0 Matelv Retro snapshot (8531100befa71c72e9e27fb1104445a5bc0b96c8). Uninstall removes the Spoken Messages panel and retains standalone Retro, including Retro installed through this installer. Existing incompatible layouts are refused. The pinned Retro source is available at https://github.com/matelv-x/stargate-retro/tree/8531100befa71c72e9e27fb1104445a5bc0b96c8 (fork of polklabs/stargate-retro); its license is included.

The Pi needs SG1 v4, a `pi` account with sudo, and internet access to prepare
selected Piper models and optional OPUS dependencies. Failed downloads identify the missing voice file or translation direction and explain how to retry. A preview prepares
private staged dependencies, while the managed SG1 files and service states
are changed only after confirmation. Some inherited diagnostics are still in Czech.
The macOS preview has an ad-hoc signature and is not notarized. The Windows
preview has no publisher signature and uses Microsoft Edge WebView2 Runtime. macOS uses the built-in WebKit framework.

## Screenshots

The following screenshots show the public 1.0 beta build 22 interface with an example gate and simulated reports.

![Installer preview with selected voices and optional Retro](../docs/screenshots/installer-preview.png)

![Dependency preparation with chevron progress and per-step progress](../docs/screenshots/installer-progress.png)

## Source and build

The Go application includes the local user interface, SSH client and a pinned add-on archive. The recovery directory contains the adapted transaction helper contributed by Matelv.

On macOS, install Go, Python 3, Git and Xcode Command Line Tools, then run:

```sh
cd desktop-installer
./build.sh
```

Packages are written to the repository's dist directory by default. SG1_INSTALLER_SOURCE can point to an exact add-on source archive or another Git checkout. Builds include macOS Intel/Apple Silicon and Windows x64/ARM64. Windows packages are provided for beta testing.
