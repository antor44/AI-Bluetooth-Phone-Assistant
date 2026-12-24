# 📞 AI Bluetooth Phone Assistant & Switchboard

![Version: 4.4](https://img.shields.io/badge/Version-4.4-brightgreen.svg)
![License: GPL v3](https://img.shields.io/badge/License-GPL%20v3-blue.svg)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-green.svg)
![Linux Only](https://img.shields.io/badge/Platform-Linux-orange.svg)

Author: Antonio R. | Version: 4.4 | License: GPL 3.0

An advanced, real-time AI telephone secretary designed to handle your mobile calls via Bluetooth. Utilizing **Google Gemini 4 Live** (with Gemini 3.8 Live as a one-click option) for conversational AI and optional extra transcription (online live transcription by Google, a second transcription at the end of the call, or local **whisper.cpp**), this system acts as a fully autonomous switchboard: it answers calls, filters SPAM, takes messages in a dedicated inbox, maintains configurable context-aware memory with AI summaries for repeat callers, and provides a sleek Web GUI to manage your communications and server state.

> ⚠️ **EXPERIMENTAL SOFTWARE — USE AT YOUR OWN RISK**
> 
> This is an experimental project distributed as-is, without warranty. It may contain bugs, missed-call scenarios, transcription errors, or other untested edge cases. Several advanced features — specifically **real-time SPAM database checking, Whitelist/Blacklist/Wildcard filtering, and Contact-Specific Custom Instructions** — are implemented but have not been thoroughly verified in real-world conditions.
>
> The assistant depends on **Google's Gemini Live service**, which is outside the author's control. Although uncommon, the connection or the model itself may occasionally fail or slow down to unusable levels. These problems originate on Google's side and are not caused by this software. In the author's experience, a paid API key or account makes no noticeable difference compared with the free tier.
>
> Users are responsible for compliance with applicable local laws regarding call recording, transcription, and AI-assisted call handling. The safest default profile is: **incoming calls only**, clear first-message disclosure to the caller, and minimal data retention.

> 🛡️ **Concerned about privacy, security, or legal compliance? Use [SPAM filter mode](#spam-filter-mode)**
>
> If legal compliance or security is a major concern for you, enable **SPAM filter mode** and select **"Leave them on the phone"** for *Numbers that are not in your contact list (and are not SPAM)*. Any call not detected as SPAM, fraudulent, or rejected by your blacklist rules stays on your phone with its own audio and is handled normally: it is only answered by you if you pick up on your phone; otherwise the phone treats it as it always does (its own anti-spam acts as usual and, if you do not answer, your carrier's voicemail service takes over, if enabled). In this configuration, **the assistant never saves call recordings or conversation transcripts** (calls can still be recorded directly on your own phone in countries where this is permitted or on older mobile OS versions).
>
> 📱 **Your phone's own anti-spam keeps working in every mode.** The spam protection of your OS/manufacturer or of a third-party app (Truecaller, Hiya...) runs on the phone, *before* the call reaches the switchboard over Bluetooth, whether SPAM filter mode is on or not. What the phone blocks or screens automatically normally never reaches the switchboard (so it is not logged there); what the phone only labels, and probably what it only silences, still arrives and is processed by the switchboard with its own filters. If you want the switchboard to process every call, you can turn those phone options off (blocked numbers, anti-spam filtering, third-party anti-spam apps and call screening) in your phone's own settings; leave them on if you prefer your phone's filter to act first. See [SPAM filter mode and your phone's own anti-spam](#phone-antispam).
>
> In short, SPAM filter mode does not alter standard smartphone behavior at all—it adds a **second, supercharged layer** on top of the anti-spam your phone already has, featuring AI-powered processing and wildcard filtering (`*` and `?`) that prioritizes filters by level whenever multiple rules overlap for the same number, capabilities that standard mobile anti-spam apps do not usually include.

## 📑 Table of Contents

1. [Overview & Features](#overview)
2. [Requirements & Compatibility](#requirements)
3. [Installation](#installation)
4. [Gemini API Key, Models, Pricing & Privacy](#api-key)
5. [Pairing Your Phone (Bluetooth)](#pairing)
6. [Running the Switchboard & Auto-Start on Boot](#running)
7. [Accessing the Web GUI from Other Devices](#access)
8. [Android App (AI Switchboard)](#android-app)
9. [Security & Network Exposure](#security)
10. [User Manual](#user-manual)
    * [Bluetooth status & phone battery](#bt-status)
    * [Assistant personality, tuning & languages](#personality-language)
    * [Call memory, summaries & limits](#call-memory)
    * [Contact rules, SPAM filtering & call-log labels](#contact-rules)
    * [SPAM filter mode](#spam-filter-mode)
    * [SPAM filter mode and your phone's own anti-spam](#phone-antispam)
    * [Call handling: handset takeover, goodbye & transcription modes](#call-handling)
    * [Audio, Echo & Voice Detection Tuning Guide (incl. hold mode)](#audio-tuning-guide)
    * [Debug traces](#debug-traces)
11. [Project Directory Structure](#directory-structure)
12. [Architecture & Design Philosophy](#architecture)
13. [License](#license)

### 🚦 Quick Start in a Nutshell
1. Check the [requirements and supported hardware](#requirements).
2. Run the [automated installer](#installation) and reboot.
3. Get your [Gemini API key](#api-key).
4. [Pair your phone](#pairing): the easiest way is the mouse-only [pairing from the Web GUI](#pairing-gui) (open the GUI first, step 5); the manual alternative is the terminal with `bluetoothctl`.
5. [Launch the switchboard](#running) and open the Web GUI (port 8501).
6. Optional: set up [remote access](#access) and the [Android app](#android-app) (read the [security notes](#security) first), and browse the [User Manual](#user-manual) to tune the assistant.


---

<a id="overview"></a>
## 🌟 1. Overview & Features

### Why use this?

<div align="center">
  <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Pi_assistant4.jpg" width="80%">
  <br><b>😲 The demonstration that Google CEO Sundar Pichai gave during the Google I/O 2018 conference.</b>
</div>

<br>

In May 2018, Google introduced its Duplex technology as a revolutionary AI assistant capable of holding natural phone conversations by simulating human speech. Despite its initial impact, the service was deployed with severe limitations, being available in only a few countries and initially restricted to Google Pixel devices. Subsequent solutions like Google Call Screen have carried similar barriers, being limited by regional blocks, carrier restrictions, and predefined functions that do not allow the user to freely customize responses or call handling.

Curiously, the flagship Duplex demos were about **outgoing** calls: the AI phoned restaurants and hair salons by itself to book appointments on behalf of the user. In the United States, outgoing AI calls are subject to strict consent rules (the FCC treats AI-generated voices as artificial voices under the TCPA), and in the European Union, the UK and many other countries automated outbound calls generally require the prior consent of the person called. For this reason, this application only supports **incoming** calls, in order to comply with the legislation approved in most countries.

To overcome these commercial barriers (but not, of course, the legal ones), I have developed this Python application that operates as an independent orchestrator from any PC or supported Linux SBC (single-board computer). By connecting to the mobile phone via Bluetooth, the system acts as a supercharged version of Google's solutions that allows answering calls (only answering, to avoid most legal restrictions for normal users) without suffering geographical blocks or depending on specific mobile hardware. This architecture offers complete and unrestricted control to manage bidirectional audio, transcribe conversations, and generate real-time responses using AI. Furthermore, it provides full control over the call history, and at any moment, the user can interrupt the AI to take manual control of the call, among many other improvements that will be added in the future.

<table>
  <tr>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Pi_assistant3.jpg" width="100%">
      <br><b>🛡️ The Ultimate SPAM Shield</b><br>Enjoy your free time in peace. The AI intercepts unknown callers, verifies their numbers against live SPAM databases, and automatically terminates telemarketing calls before they bother you. It works on top of your phone's own anti-spam, which keeps acting first.
    </td>
    <td width="3.5%"></td>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Pi_assistant2.jpg" width="100%">
      <br><b>🛠️ Hands-Free & Deep Work</b><br>Perfect for mechanics, freelancers, or programmers. Maintain your flow state or keep working with dirty hands while your AI secretary gracefully handles clients and takes detailed messages.
    </td>
    <td width="3.5%"></td>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Pi_assistant1.jpg" width="100%">
      <br><b>🎶 Your free time, protected.</b><br>Even a call from Mom during a concert gets answered: the whole setup fits in your pockets, and you decide later whether to call back. Or, if Mom is not one to be trifled with, you can jump in and take over the call in the middle of her conversation with the AI.
    </td>
  </tr>
</table>

> 📶 **No Wi-Fi around? The required Internet connection can come from the phone itself: just turn on its Wi-Fi hotspot (also called tethering or mobile hotspot) and share its mobile data.**

> 📱 **Your phone's own spam protection is not replaced.**
> The switchboard is a second layer behind it. The anti-spam built into your phone or installed as a third-party app acts first, on the phone, in every mode: calls it blocks or screens automatically normally never arrive over Bluetooth, so the switchboard neither answers nor logs them, while calls it merely labels (and probably those it only silences) still arrive and go through the switchboard's own filters. If you want the switchboard to process every call, you can turn off those phone options (blocked numbers, anti-spam filtering, third-party anti-spam apps, call screening) in your phone's own settings, or leave them on if you prefer your phone's filter to act first. Details in [SPAM filter mode and your phone's own anti-spam](#phone-antispam).

<br><br>

### Main Features

* **⚡ Gemini 4 Live:** the voice of the calls uses **`gemini-4-live`** by default, which Google documents as answering faster than 3.8. **`gemini-3.8-live`** stays available: choose it in the *🤖 Models in use* panel and it is used from the next call.
* **📲 Pair and remove phones with the mouse:** the *Phone Bluetooth connection* section of the Web GUI searches for devices, pairs the phone you click and removes the old one (restarting Bluetooth, oFono and the audio services), without the terminal. See [Pairing from the Web GUI](#pairing-gui).
* **🗣️ Real-Time Voice AI (`gemini-4-live` or `gemini-3.8-live`):** Low-latency bidirectional conversation with a voice you choose among the 30 prebuilt voices (see [Choosing the Voice of the Secretary](#voice-choice)), accent profile, and VAD/audio tuning from the Web GUI.
* **⏱️ Long calls:** the AI conversation is not cut when Google closes its connection after about 10 minutes. No call lasts more than 30 minutes.
* **👋 Natural greeting:** choose between an exact greeting (for legal notices) and an adaptive one that sounds like a person. The style can be set in general, for each category or for each whitelist number or wildcard.
* **📱 Calls left to the phone:** mark a whitelist number (or all calls while the switchboard is paused) and the call stays on your phone with its own audio.
* **🛡️ SPAM filter mode:** every call stays on your phone, with its own audio, except SPAM, which is hung up. Unknown numbers can stay on the phone too or be answered by the AI. Nothing you configured is erased: the options that do nothing meanwhile are greyed out. It is an extra layer: your phone's own anti-spam (system or third-party app) keeps acting first, in every mode You can turn those phone options off in your phone's settings if you want the switchboard to process every call (see [details](#phone-antispam)).
* **🤖 Models panel:** the Web GUI shows which Google model does each task, the plan of your key, the requests made today and the free limits, and warns you when a daily limit is reached.
* **🌐 Multilanguage secretary:** switch it on and she greets in your language and goes on in the language of the caller, only in the languages you allow or, if you leave the list blank, in any (see [Voice & Language Configuration](#voice--language-configuration)). Off, she only speaks the system language, as before.
* **🔁 Calls in another language, translated:** when the caller spoke a language other than the main one, the messages left for you are saved in the main language (the original stays below, in small letters) and the call log shows each line of the transcript with its translation next to it. One extra request to the text model, only for those calls (see [Voice & Language Configuration](#voice--language-configuration)).
* **🔊 Noise or echo warning (optional):** when the line is so bad that the caller keeps cutting the secretary without being heard, she tells the caller once, kindly, that the sound reaches her poorly. Off by default (see [Noise or echo warning](#noise-warning)).
* **👁️ Visible and ordered sections:** hide the parts of the Web GUI you do not use and move the others up or down inside their column with ▲ ▼ (for example, the secretary's identity at the top of the third column). The page loads faster, which you notice most on the phone, and nothing is erased. The audio, echo and voice-detection block starts folded.
* **🛠️ Web GUI maintenance:** start and stop the switchboard, check a number for SPAM from the call log and update Linux from the panel.
* **💾 Gentle on SD cards / eMMC:** the switchboard writes to disk as little as possible.
* **📶 Hardware-Agnostic Bluetooth HFP & Auto-Reconnect:** Works with any smartphone via `BlueZ`, `oFono`, and `PipeWire`. Includes an automatic Bluetooth reconnection watchdog and link counters. The Web GUI shows whether the phone is connected, whether its **call profile** (the oFono modem that carries the calls) is ready, and the **phone battery** when the phone reports it.
* **📱 Live Handset Takeover:** Pick up your phone or switch audio away from Bluetooth mid-call to pause the AI, and switch back to Bluetooth to resume (see [Live handset takeover](#live-handset-takeover)).
* **⏳ Smart Hold, Goodbye & Priority Handling:** Detects hold requests (`on_hold`) and treats hanging up as an *intention* that the caller can still cancel (see [Hold mode](#hold-mode) and [Goodbye and hanging up](#goodbye-and-hanging-up)), extends wait times when priority keywords (*doctor, hospital, lawyer, court...*) are heard, and gives a polite warning before hanging up on dead air.
* **🔒 Deterministic Security Guardrails (`CallPolicyEngine`):** Prevents premature hangups during holds, protects private owner data (such as surnames), and asks the caller to identify themselves politely (at most twice with the Exact greeting, once with the Adaptive one).
* **🛡️ Live SPAM Protection & Contact Rules:** Queries online SPAM databases (`curl_cffi`) with SQLite caching (the services depend on the country: change their URLs if you are not in the country of the language you use), supports exact and wildcard (`626288*`) Whitelist/Blacklist rules, and allows custom AI instructions per contact.
* **🏷️ Custom Tags, Icons & Notes per Contact Rule:** the custom tag (with a color icon) and the note of a contact rule apply to every call of that number or wildcard, past calls included (see [Contact rules, SPAM filtering & call-log labels](#contact-rules)).
* **📬 Dedicated Caller Messages Inbox:** Stores messages captured via `save_message` with exact date/time, caller name, phone number, Read/Unread filters and a button to mark all the messages as read at once.
* **🎙️ Optional Online Transcription (`gemini-3.5-transcribe-live`):** A second, independent live transcription of the caller, made in parallel by Google. It gets a language hint and a vocabulary (the assistant's name, your name and extra names or terms you enter in the Web GUI), so names and technical words come out better. Only the caller's speech is sent, and if it fails the call is not affected. See [Pricing](#pricing).
* **📝 AI Summaries & Call Classification:** after every call the AI writes a short summary and classifies the call (`PERSONAL`, `WORK`, `PRIORITY`, `SPAM`, `GENERAL`). Both are shown in the call log.
* **🧠 Tiered Call Memory:** the secretary can remember earlier calls, with a priority system (number rule > category rule > general). The memory is off by default (0 calls) until you switch it on. By default she receives the summaries of those calls; optionally, the full conversations of the caller's own number. The memory has limits, and sending full conversations uses a lot more quota and can slow down small devices (see [Call memory, summaries & limits](#call-memory)).
* **🎙️ Stereo MP3 Call Recording & Local Monitoring:** Saves synchronized stereo MP3 recordings (Left = Caller, Right = AI) and isolated caller tracks via `lameenc` (WAV fallback). Supports local speaker monitoring with independent volume control while keeping the PC microphone isolated.
* **🌍 Remote Access (Tor) & Android App:** Optional built-in private Tor onion service with QR pairing and a free Android companion app that polls for new message and call notifications without Google/Firebase push servers.

### 📸 Screenshots

#### Terminal View (Live Call Processing)

*Real-time processing showing User audio chunks, D-Bus interaction, Gemini AI responses, and Whisper.cpp noise filtering.*
![Terminal Output Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/assistant1.jpg)
![Terminal Output Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/assistant2.jpg)
![Terminal Output Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/assistant3.jpg)
![Terminal Output Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/assistant4.jpg)

#### Web GUI (Control Panel & Call Log)

*Streamlit-based GUI for managing call transcripts, caller messages inbox, SPAM rules, category memory, audio/VAD parameters, and AI personality settings.*
![GUI Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/browser_guy3.jpg)
![GUI Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/browser_guy2.jpg)
![GUI Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/browser_guy4.jpg)
![GUI Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/browser_guy1.jpg)
![GUI Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/browser_guy5.jpg)


---

<a id="requirements"></a>
## 🧰 2. Requirements & Compatibility

### 🌍 Tested Hardware & OS Compatibility
This codebase interacts at a low level with Linux D-Bus, BlueZ, oFono, PipeWire, and WirePlumber. Because Bluetooth SCO (Synchronous Connection-Oriented) voice routing is sensitive to kernel drivers and audio session managers, **only the following configurations have been verified and are officially supported**:

1. **Standard x86_64 PC:**
   * **OS:** **Xubuntu / Ubuntu 24.04 LTS (Noble Numbat)**.
   * **Audio/BT Stack:** PipeWire 1.0.x, WirePlumber 0.4.x (`.lua` configuration), BlueZ 5.72, and oFono.

2. **ARM Single-Board Computer (SBC) — Orange Pi Zero 3 (Allwinner H618):**
   * **OS (Exact Image Verified):** **`Armbian_25.5.1_Orangepizero3_noble_current_6.12.23_xfce_desktop`** (Ubuntu 24.04 LTS Noble with XFCE Desktop environment, which includes the full user session stack equivalent to Xubuntu 24.04 LTS).
   * **Bluetooth Hardware Requirement:** The onboard Allwinner/Unisoc combo chip (`sprdbt_tty`) has kernel limitations when handling bidirectional SCO voice channels and is automatically blacklisted by the installer. **An external USB Bluetooth adapter (e.g., Realtek RTL8761BU USB 5.1 dongle) is required.**
   * **SBC Audio Note:** The onboard Allwinner platform audio codecs (`alsa_card.platform-*`) exhibit DMA clock multiplier bugs on mainline kernels when running headless and are automatically disabled in WirePlumber in favor of the persistent `auto_null` clock source. To monitor calls locally via speakers on the Orange Pi Zero 3, use an external **USB sound card or USB speaker** (`alsa_card.usb-*`).

<table>
  <tr>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Orange_Pi_Zero_3_powerbank1.jpg" width="100%">
      <br><b>🔋 Portable SBC example</b><br>An Orange Pi Zero 3 with only 1.5 GB of RAM, connected to the router via Wi-Fi and powered by a power bank.
    </td>
    <td width="3.5%"></td>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Orange_Pi_Zero_3_powerbank2.jpg" width="100%">
      <br><b>🔍 Close-up</b><br>A closer look at the board, showing the details of a simple metal case.
    </td>
    <td width="3.5%"></td>
    <td width="31%" align="center" valign="top">
      <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/Orange_Pi_Zero_3_powerbank3.jpg" width="100%">
      <br><b>🔵 External USB Bluetooth</b><br>Detail of the USB Bluetooth dongle that replaces the defective onboard chip of the Zero 3.
    </td>
  </tr>
</table>
<div align="center">
  <img src="https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/mobile1.jpg" width="80%">
  <br><b>🔌 An expansion board with two extra USB ports and an audio output is also sold for this SBC. However, the onboard audio output is disabled as well (see the SBC Audio Note above), so to monitor call audio locally it is recommended to use a USB sound card or USB speakers.</b>
</div>
<br>

> ⚠️ **CRITICAL PERFORMANCE WARNING FOR ARM SBCs (Keep `whisper.cpp` Disabled):**
> 
> **Transcription Mode** defaults to **"Disabled (Gemini Live only)"** and `install_system_deps.sh` skips compiling `whisper.cpp` unless `--with-whisper` is passed. On ARM single-board computers (such as the Orange Pi Zero 3 or other modest SBCs), **keep local `whisper.cpp` transcription disabled**; if you want a better transcript there, the *Online real-time* and *Gemini at end of call* modes run on Google's side and cost the board nothing. Running local Whisper inference on low-power ARM CPUs will saturate all cores at 100%, starving the real-time PipeWire audio threads and **causing the board to freeze or hang even when using the smallest (`tiny` or `base`) models**.

> ⚠️ **Note on Other SBCs & Linux Distributions:**
> 
> * **Minimal / Stripped-down OS images (e.g., DietPi, Armbian Minimal):** Not recommended. They run as `root` by default (where PipeWire is blocked by `ConditionUser=!root`) and lack `dbus-user-session` and `libpam-systemd`.
> * **Non-24.04 Distributions (Debian 13 Trixie, Ubuntu 26.04 LTS, Fedora 40+, Arch):** Newer distributions transition to WirePlumber 0.5+ and PipeWire 1.4+, which deprecate `.lua` scripts and alter `oFono` vs `native` HFP socket arbitration. While fallback `.conf` templates are generated by the script, **Ubuntu 24.04 LTS (Xubuntu 24.04 on PC / Armbian 24.04 Noble XFCE on Orange Pi Zero 3)** is strongly recommended for reliable operation.
> * **Other ARM SBCs (Raspberry Pi, Rockchip, etc.):** Untested. If attempting installation on another SBC, use an Ubuntu 24.04 LTS Desktop image, an external USB Bluetooth dongle, and keep local `whisper.cpp` transcription disabled.

### 🎧 Complex Bluetooth Scenarios
1.  **Headsets and Speakers Connected Simultaneously:** If you have Bluetooth headphones or speakers connected to the same Bluetooth adapter as the paired phone, the script extracts the phone's specific MAC address and forces the HFP profile **only on the phone**, leaving your other Bluetooth audio devices alone. *(Note: depending on your BT chip bandwidth, handling A2DP music and HFP bidirectional audio simultaneously may cause slight audio drops. Simultaneous operation of additional Bluetooth headphones or speakers during phone calls has not been tested).*
2.  **Multiple Phones:** The current AI-Bluetooth-Phone-Assistant version does not distinguish between multiple mobile phones paired simultaneously. This is a limitation of the current implementation, not an inherent Bluetooth or Linux limitation. **Only one mobile phone should be paired at a time** to avoid conflicts and ensure reliable call handling. The code may be extended in the future to support multiple phones independently (see [Switching Phones / Unpairing Old Devices](#switching-phones) below for instructions on how to unpair old phones when switching devices).

### 📶 Internet Connection

An Internet connection is currently required for the phone assistant to access Google AI models and external services, including websites used to check phone numbers and identify potential spam or fraudulent calls.

The connection can be provided through Ethernet, Wi-Fi, or USB tethering from your mobile phone.

> ⛺📲 **No Wi-Fi network available?** You can use your phone's mobile data instead. Simply enable its Wi-Fi hotspot (also known as tethering or mobile hotspot) and connect the computer to it.

---

<a id="installation"></a>
## 🛠️ 3. Installation

> 🆘 **Something is not working, or you are lost during the installation?**
> Simply upload (or copy and paste) this very `README.md` file into an AI chat assistant such as Claude, ChatGPT or Google Gemini, describe your problem or paste the error message, and ask it to help you solve it.

### Automated Installation (Recommended for Xubuntu 24.04 PC & Orange Pi Zero 3 Armbian 24.04 XFCE)
Clone the repository and run the automated dependency installer:

```bash
git clone https://github.com/antor44/AI-Bluetooth-Phone-Assistant.git
cd AI-Bluetooth-Phone-Assistant
chmod +x install_system_deps.sh my_gui.sh
```
```bash
# Standard installation (uses Gemini Live native transcription, skips whisper.cpp compilation):
./install_system_deps.sh
```
```bash
# Optional (Desktop PCs): Pass --with-whisper to also compile whisper.cpp and download GGML models:
./install_system_deps.sh --with-whisper
```
```bash
# Optional: Pass --with-tor to also install tor and openssl (only needed for Remote Access over Tor).
# The flags can be combined, e.g. ./install_system_deps.sh --with-tor --with-whisper
./install_system_deps.sh --with-tor
```
The installer always installs the MP3 encoder `lameenc` for call recordings (if it cannot be installed, recordings are saved as WAV instead). It must be run from the installation directory (`~/AI-Bluetooth-Phone-Assistant` by default); it creates and manages the Python virtual environment (`venv`) by itself, so you do not need to activate it.

The switchboard runs its own private Tor instance, so the system-wide `tor` service installed by `--with-tor` is not needed. To disable it: `sudo systemctl disable --now tor`.

> **Tor version:** since 28 October 2026 the Tor network no longer accepts Tor 0.4.8 or older. The `tor` program used by the switchboard must be **0.4.9 or newer** (check with `tor --version`). Ubuntu 24.04 (and Armbian based on it) receives a 0.4.9 build through its normal updates (`sudo apt update && sudo apt upgrade`). Keep it updated: the Tor Project has been publishing security fixes every few weeks. Other distributions may still ship an older one; in that case install Tor from the Tor Project's own package repository (<https://support.torproject.org/apt/tor-deb-repo/>).

After the installer finishes, **reboot your machine once** (`sudo reboot`) so user groups, D-Bus permissions, and Bluetooth kernel rules take effect.

### Updating an Existing Installation
Run these commands on the PC, or on the Orange Pi / SBC over SSH (adjust the path if you cloned the project elsewhere):
```bash
cd ~/AI-Bluetooth-Phone-Assistant
git pull
./install_system_deps.sh
```
Add `--with-tor` and/or `--with-whisper` if you want those optional components (see above). Existing databases are migrated automatically.

* **Local changes:** if you modified any project file (for example `languages/*`), back it up first, because `git pull` may refuse to overwrite it.
* **Custom languages:** copy the new keys from the English or Spanish files and translate them (see *Localization*).
* **Restart:** if you launch it manually, close it and run `./my_gui.sh` again (it can be started from any directory and activates the `venv` automatically). If you use the systemd service: `systemctl --user restart ai-switchboard.service`.

### Manual Installation Steps (Reference)

#### 1. System Dependencies (Ubuntu 24.04 LTS)
```bash
sudo apt update
sudo apt install --install-recommends ofono bluez bluez-tools pipewire pipewire-pulse pipewire-audio pipewire-alsa wireplumber libspa-0.2-bluetooth libspa-0.2-modules pulseaudio-utils dbus-user-session rtkit sqlite3 python3-venv python3-dbus python3-gi python3-gi-cairo gir1.2-glib-2.0 build-essential cmake git pkg-config rfkill curl wget
```
*(On Armbian SBCs, also install `sudo apt install armbian-firmware-full` so external USB Bluetooth adapters load their required firmware).*

*(Optional, only for Remote Access over Tor:)* `sudo apt install tor openssl` — Tor must be version 0.4.9 or newer (see the *Tor version* note above).

#### 2. Crucial Permissions Step
```bash
sudo usermod -aG bluetooth,audio,video,netdev,plugdev,dialout,sudo $USER
sudo loginctl enable-linger $USER
sudo reboot
```

#### 3. Python Environment
Requires Python 3.10+. Use a virtual environment with `--system-site-packages` so `dbus-python` and `PyGObject` are inherited:
```bash
python3 -m venv --system-site-packages venv
source venv/bin/activate
pip install google-genai aiohttp curl_cffi streamlit lameenc "protobuf>=5.26.1,<7.0.0"
```

#### 4. Installing `whisper.cpp` (Optional, for PCs)
> ⚠️ **Reminder for SBC users:** On ARM SBCs (like the Orange Pi Zero 3), keep local `whisper.cpp` disabled in the Web GUI settings (`Disabled - Gemini Live only`) as even the smallest Whisper models can cause the board to hang during calls.

1. **Clone and compile:**
   ```bash
   cd ~
   git clone https://github.com/ggml-org/whisper.cpp.git
   cd whisper.cpp
   cmake -B build
   cmake --build build -j --config Release
   sudo ln -sf "$HOME/whisper.cpp/build/bin/whisper-cli" /usr/local/bin/whisper-cli
   ```
2. **Download models:**
   ```bash
   bash ~/whisper.cpp/models/download-ggml-model.sh base
   mkdir -p ~/AI-Bluetooth-Phone-Assistant/models
   ln -s ~/whisper.cpp/models/ggml-base.bin ~/AI-Bluetooth-Phone-Assistant/models/ggml-base.bin
   ```


---

<a id="api-key"></a>
## 🔑 4. Gemini API Key, Models, Pricing & Privacy

This application relies on the **Google Gemini API**. It uses **`gemini-4-live`** (or **`gemini-3.8-live`**, your choice) for real-time, low-latency voice conversation and one **text model** for everything done outside the live conversation: SPAM evaluation, the analysis and summary of each call and, if you choose that transcription mode, the correction of the transcript at the end of the call. The names of all the models, with their reference limits and prices, are in the file `defaults.json` (which also holds the initial values of the settings, shared by the switchboard and the Web GUI): it is the only place to edit if Google renames or retires a model.

### 1. How to Obtain and Set Your API Key
1. Go to **[Google AI Studio](https://aistudio.google.com/)**.
2. Sign in and click **"Get API key"** -> **"Create API key"**.
3. Export the key in your `~/.bashrc`:
   ```bash
   echo 'export GEMINI_API_KEY="YOUR_API_KEY_HERE"' >> ~/.bashrc
   source ~/.bashrc
   ```

### 2. Which Models Are Used
The Web GUI has a **🤖 Models in use** panel (settings column). It shows which model does each task, the requests made today, the free limit (or the price, if your key is a paid one) and whether a limit has been reached. Tell the panel if your key is **free** or **paid**: the program cannot know it, and the limits and the privacy text shown depend on it.

| Task | Model | Can you change it? |
|---|---|---|
| Voice of the calls | `gemini-4-live` (default) or `gemini-3.8-live` | Yes, in the panel (applies from the next call) |
| Online transcription of the caller (optional) | `gemini-3.5-transcribe-live` | Only on or off, in *Transcription Mode* |
| SPAM check, call analysis and summary, end-of-call text | `gemini-3.5-flash-lite` (recommended), `gemini-helium` or `gemma-4-26b-a4b-it` | Yes, in the panel |

*   **`gemini-4-live`** is the default voice model. It is a unified real-time audio model: its default mode (the one used here, `thinking_level` not sent, which Google documents as the same as `MINIMAL`) cuts the time to the first audio by more than 3 times compared to Gemini 3.8 Live and adds an upgraded voice activity detection for noisy telephone (8 kHz) audio. The deeper reasoning levels (`LOW`, `MEDIUM`, `HIGH`) are **not** used: they need asynchronous tools and a different turn tracking that this program does not implement. Its pricing is the one on Google's page (below). You can switch to **`gemini-3.8-live`** in the panel at any time.
*   **`gemini-3.5-flash-lite`** is fast, understands audio (needed to correct the transcript at the end of the call) and has a paid plan for private use.
*   **`gemma-4-26b-a4b-it`** has many more free requests per day, but it cannot listen to the recording (no end-of-call correction with Gemini), follows the requested answer format less strictly and **exists only on the free plan**: there is no paid plan to choose, so the free-plan terms always apply (see the next point).
*   **`gemini-helium`** replaces `gemini-4-hydrogen` at the same price (about 5 times more expensive than `gemini-3.5-flash-lite`, see the prices below). It supports audio, has a free tier with tight limits (see the table below) and a paid plan, and is configured with `thinking_level: "minimal"` to reduce response time and output-token usage. For the SPAM check and the summaries the recommended model is enough; Helium is there for those who want to try it. Saved selections of `gemini-4-hydrogen` migrate automatically to `gemini-helium`.
*   If you saved a model that is no longer offered, the program replaces it with the one configured in `replaces` inside `defaults.json` (or the recommended one otherwise) and the panel tells you once.

### 3. Free Plan vs. Paid Plan — Privacy & Terms of Use
*   **Free plan (unpaid quota):** outside the European Economic Area (EEA), Switzerland and the United Kingdom, Google uses what you send (here: caller numbers, transcripts and audio) to improve its products, and human reviewers may read it. Google asks not to send sensitive, confidential or personal information to unpaid services, and phone calls usually contain it.
*   **Paid plan (a Google Cloud project with billing enabled):** Google does not use your prompts, audio or answers to improve its products. It logs them for a limited time only to detect abuse and to meet legal duties. **For a privacy-focused deployment, the paid plan is recommended.**
*   **In the EEA, Switzerland and the United Kingdom,** Google's terms apply the data terms of the paid plan to the free quota too, so the free plan does not use your data to improve its products there either.

> ⚠️ **Google's terms (EEA, Switzerland, UK).** Google's Gemini API terms state that applications made available to users in the EEA, Switzerland or the UK may only use Paid Services (an API key with billing enabled). This is not legal advice; please read the terms: [ai.google.dev/gemini-api/terms](https://ai.google.dev/gemini-api/terms)

### 4. Free Limits and What Happens When One Is Reached
Google no longer publishes the free limits per model in its documentation: the real ones for your project are in **[AI Studio → Rate limits](https://aistudio.google.com/rate-limit)**, and Google changes them without notice. The values read on 2026-11-17 and kept in `defaults.json` as a reference (the panel shows them with their date) are:

| Model | Free limit (reference) |
|---|---|
| `gemini-4-live` | no daily request limit; about 65,000 tokens per minute |
| `gemini-3.8-live` | no daily request limit; about 65,000 tokens per minute |
| `gemini-3.5-transcribe-live` | no daily request limit; about 20,000 tokens per minute |
| `gemini-3.5-flash-lite` | 500 requests per day, 15 per minute, about 250,000 tokens per minute |
| `gemma-4-26b-a4b-it` | 14,400 requests per day, 30 per minute, about 16,000 tokens per minute |
| `gemini-helium` | 20 requests per day, 5 per minute, about 250,000 tokens per minute |

*   Each model has its own counter. Daily limits renew at **midnight Pacific time** (the panel shows the hour in your time zone). Note that `gemma-4-26b-a4b-it` has a tight per-minute token limit (~16,000 tokens/min), so checking several SPAM lookup pages in a row can hit the per-minute limit briefly even when plenty of daily requests remain.
*   A call can use from a few to about thirty text-model requests (one per SPAM provider checked, up to 12 quick decisions, one analysis). Numbers already checked are remembered for days, so they cost nothing.
*   **When the text model reaches its limit the voice of the calls keeps working.** The program stops asking that model until it is renewed, instead of insisting: new numbers are not checked for SPAM and **are not remembered as clean**; the quick decisions (such as whether a goodbye was meant) use the basic rules only; and the call is saved without summary or tag, with a note that the analysis was not available. The panel shows the model as blocked and the hour at which it is back, and the console of the daemon says the same.
*   The requests are counted by this program, so the panel can differ a little from AI Studio.

<a id="pricing"></a>
### 5. Approximate Pricing (Pay-As-You-Go)
*   **Real-Time Voice Calls (`gemini-4-live`):** audio input $3.00 / 1M tokens (about $0.005 per minute of connected call audio, silence included) and audio output $12.00 / 1M tokens (about $0.018 per minute of assistant speech), according to Google's model page. The token prices are the same as those of Gemini 3.8 Live; the only figure that differs in `defaults.json` is the per-minute input one (0.005 here, 0.0045 for 3.8), because that is what each page states.
*   **Real-Time Voice Calls (`gemini-3.8-live`, optional):**
    *   *Audio Input:* $3.00 / 1M tokens (about $0.0045 per minute of connected call audio, silence included; Google rounds this figure to $0.005/min).
    *   *Audio Output:* $12.00 / 1M tokens (~$0.018 per minute of assistant speech).
    *   *(A typical short 2-minute phone call costs around $0.04–$0.06; longer calls with many turns cost more because the Live API re-processes the accumulated session context on each turn and also bills small text/instruction tokens).*
*   **Online Transcription (`gemini-3.5-transcribe-live`, optional):** only the caller's speech is sent.
    *   *Audio Input:* $3.50 / 1M tokens (~$0.005 per minute of speech sent).
    *   *Text Output:* $21.00 / 1M tokens (~$0.004 per minute).
    *   *About $0.009 per minute of speech sent, according to the public pricing information; check Google's pricing page for the current figures.*
*   **Text Processing, Summaries & SPAM (`gemini-3.5-flash-lite`):** $0.30 / 1M tokens of input (text or audio) and $2.50 / 1M tokens of output (usually well under one cent per call). `gemma-4-26b-a4b-it` has no paid plan.
*   **Text Processing with `gemini-helium` (optional):** $1.50 / 1M tokens of input and $7.50 / 1M tokens of output (thinking tokens count as output; configured with `thinking_level: "minimal"` to reduce latency and output-token cost).

Prices change: check [Google's pricing page](https://ai.google.dev/gemini-api/docs/pricing) for the current figures.


---

<a id="pairing"></a>
## 📲 5. Pairing Your Phone (Bluetooth)

There are two ways to pair the phone:

1. **From the Web GUI (the easiest, recommended):** everything is done with the mouse, no commands. See [Pairing from the Web GUI](#pairing-gui). It also lets you remove the old phone and restart the Bluetooth and audio services when you change phones.
2. **From the terminal with `bluetoothctl` (manual alternative):** the reference procedure, useful if the Web GUI cannot pair your phone. See [Pairing a Phone with `bluetoothctl`](#pairing-bluetoothctl).

> 💡 Since the Web GUI is served by `./my_gui.sh`, launch the switchboard first (see [Running the Switchboard](#running)), open the GUI and use the section **Phone Bluetooth connection → 📲 Pair or remove phones**.

<a id="pairing-gui"></a>
### Pairing from the Web GUI (the easiest way)
You can pair a phone without the terminal, using only the mouse. In the **Phone Bluetooth connection** section open **📲 Pair or remove phones** (the switchboard must be running):

1. On the phone, turn Bluetooth on and keep its Bluetooth settings screen and the screen open.
2. Press **🔍 Search for devices**. For about 15 seconds the list fills with the phones nearby (tick *Show also devices that are not phones or have no name* to see everything). You may need to turn on the search for devices on the phone too; if the phone is not found, turn the phone's Bluetooth off and on again, and if the search keeps failing restart the server.
3. Press **Pair** next to your phone. The panel shows a code: check that it is the same on the phone and **accept the request on the phone**. The switchboard answers *yes* to the question of the terminal by itself, then trusts and connects the phone, which are the same steps as below.

Behind the buttons the switchboard runs exactly the `bluetoothctl` sequence of the next section. Nothing is done while a call is in progress. The panel has an option, on by default, to allow all this; turn it off if you prefer to pair only from the terminal.

> ⚠️ This function could not be tested against every phone model. If the pairing from the panel fails, use the terminal procedure below, which is the reference one.

**Removing the old phone** (see [Switching phones](#switching-phones)): in the same panel, under *Remove a phone and reset audio and telephony*, press **Remove** next to the old phone and confirm. With the box *Also restart Bluetooth, oFono and the audio services* ticked (recommended) the switchboard also does the restart of the commands below. Restarting Bluetooth and oFono needs administrator rights: if your user cannot use `sudo` without a password, type the sudo password in the box of the panel (leave it empty if your user does not need one). It travels in a file in RAM (`/dev/shm`, readable only by your user) that is deleted as soon as the switchboard reads it; it is never saved in the database or on disk. The button *Only restart Bluetooth, oFono and audio services* does that restart without removing any phone.

<a id="pairing-bluetoothctl"></a>
### Pairing a Phone with `bluetoothctl` (the reference procedure)
Establishing an active bidirectional Hands-Free profile between Linux and your smartphone requires explicit agent authentication via `bluetoothctl`.

*Desktop GUI tools typically fail to negotiate the bidirectional HFP voice channel properly. If the pairing from the Web GUI does not work with your phone, pair from the terminal:*

1. **Launch `bluetoothctl`:**
   ```bash
   bluetoothctl
   ```
2. **Execute pairing sequence securely:**
   ```text
   power on
   ```
   ```text
   agent on
   ```
   ```text
   default-agent
   ```
   ```text
   scan on
   ```
   Wait for your phone to appear, then run:
   ```text
   pair XX:XX:XX:XX:XX:XX
   ```
   **CRUCIAL STEP:** In the terminal, it will ask `[agent] Confirm passkey XXXXXX (yes/no):`. **You MUST type `yes`** on the terminal *and immediately press Confirm/Accept on your Smartphone's screen at the same time!*

3. **Establish final trust:**
   ```text
   trust XX:XX:XX:XX:XX:XX
   ```
   ```text
   connect XX:XX:XX:XX:XX:XX
   ```
   ```text
   quit
   ```

<a id="switching-phones"></a>
### Switching Phones / Unpairing Old Devices (Crucial for oFono!)
If you change your smartphone, **you must remove the old phone from BlueZ**. Leaving an old phone paired will cause `oFono` to repeatedly fail (`org.ofono.Error.Failed`) on startup and can result in silent calls (no audio) on the new phone due to conflicting HFP modem cards.

1. **List currently paired devices to find the old phone's MAC address:**
   ```bash
   bluetoothctl devices
   ```
2. **Remove the old phone and reset the audio/telephony services:**
   ```bash
   # Stop the switchboard if running
   systemctl --user stop ai-switchboard.service 2>/dev/null || true

   # Remove the old phone (replace with your old phone's MAC)
   bluetoothctl remove AA:BB:CC:DD:EE:FF

   # Restart Bluetooth, oFono, and PipeWire cleanly
   systemctl --user stop wireplumber pipewire pipewire-pulse
   sudo systemctl restart bluetooth ofono
   sleep 2
   systemctl --user start pipewire pipewire-pulse wireplumber
   ```
3. **Pair your new phone using the `bluetoothctl` terminal procedure described in [Pairing a Phone with `bluetoothctl`](#pairing-bluetoothctl).**
   *(Tip: When placing your first test call on a newly paired smartphone, turn up the Bluetooth in-call volume on the phone itself and verify that "Phone Calls" / "Call Audio" is enabled in the phone's Bluetooth settings for this device).*


---

<a id="running"></a>
## ⚙️ 6. Running the Switchboard & Auto-Start on Boot

### Manual Launch

On a desktop PC:
```bash
./my_gui.sh
```

On a headless SBC (e.g., Orange Pi Zero 3 via SSH) or to expose the Web GUI over your local network:
```bash
./my_gui.sh --lan
```
Then open `http://<YOUR_DEVICE_IP>:8501` from any browser on your local network.

<a id="gui-exposure"></a>
#### 🔒 When is the Web GUI exposed to the local network?
The launcher decides who can reach the Web GUI (port 8501) like this:

| How you launch it | Desktop session detected? | Web GUI reachable from |
| :--- | :--- | :--- |
| `./my_gui.sh` | Yes | Only the device itself (`localhost`) |
| `./my_gui.sh` | **No** (for example, over plain SSH) | **Your whole local network** (`0.0.0.0`) |
| `./my_gui.sh --lan` (or `--headless`) | Any | Your whole local network (`0.0.0.0`) |
| `./my_gui.sh --local` | Any | Only the device itself (`localhost`) |

A desktop session is detected when the `DISPLAY` or `WAYLAND_DISPLAY` environment variable has a value. These variables are normally empty when you log in over SSH, so **launching `./my_gui.sh` from an SSH session without any argument opens the Web GUI to your local network automatically** (a connection made with `ssh -X` or `ssh -Y` sets `DISPLAY` and counts as a desktop session).

Because the Web GUI has no login (see the security warning below), you may not want this automatic behavior. Add `--local` to turn it off:

```bash
./my_gui.sh --local
```

With `--local` the Web GUI listens only on `127.0.0.1`, even when no desktop is detected, and nobody else on your network can open it. To use it from another computer, create an SSH tunnel from that computer and then open `http://localhost:8501` in its browser:

```bash
ssh -L 8501:localhost:8501 <user>@<YOUR_DEVICE_IP>
```

`--local` cannot be combined with `--lan` or `--headless`. It only affects the Web GUI: the assistant daemon starts as usual (in a new terminal window if there is a desktop, in the background otherwise).

### Automatic Startup on Boot (Systemd User Service)
To run the AI Switchboard automatically in the background whenever your PC or SBC boots up (without needing to log in via SSH or open a terminal), configure a `systemd` user service:

```bash
mkdir -p ~/.config/systemd/user

cat << 'EOF' > ~/.config/systemd/user/ai-switchboard.service
[Unit]
Description=AI Bluetooth Phone Assistant & Web Switchboard
After=network-online.target pipewire.service pipewire-pulse.service wireplumber.service
Wants=pipewire.service pipewire-pulse.service wireplumber.service

[Service]
Type=simple
WorkingDirectory=%h/AI-Bluetooth-Phone-Assistant
ExecStartPre=/bin/sleep 5
ExecStart=/bin/bash %h/AI-Bluetooth-Phone-Assistant/my_gui.sh --lan
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF

# Enable user session persistence and start the service
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now ai-switchboard.service
```

> 🔒 This service starts the Web GUI with `--lan`, so it is reachable from your local network. If you prefer to keep it reachable only from the device itself, replace `--lan` with `--local` in the `ExecStart` line (and reach it through an SSH tunnel, see *Manual Launch*).

#### Controlling the Background Service
You can manage the service at any time from your terminal (as well as pausing/stopping the daemon or rebooting the server from the Web GUI):

* **Stop the switchboard (stops both the AI daemon and Web GUI):**
  ```bash
  systemctl --user stop ai-switchboard.service
  ```
* **Start the switchboard:**
  ```bash
  systemctl --user start ai-switchboard.service
  ```
* **Restart the switchboard:**
  ```bash
  systemctl --user restart ai-switchboard.service
  ```
* **View real-time console logs (press `Ctrl+C` to exit log view without stopping the service):**
  ```bash
  ./my_gui.sh --logs
  # or directly:
  journalctl --user -u ai-switchboard.service -f -n 100 -a -o cat
  ```
  > The `-a -o cat` options matter: without them `journalctl` hides lines that contain colours/emojis. If your system keeps user services in the system journal, add yourself to the journal group once (`sudo usermod -aG systemd-journal $USER`, then log out and in); `./my_gui.sh --logs` handles that case automatically.

  > `./my_gui.sh` starts the daemon again by itself, after 5 seconds, if it dies by itself (a crash or an error), also when you start the daemon with the *Start Daemon* button of the Web GUI. It does not start it again when you stop it from the Web GUI, with Ctrl+C or by stopping the service, and it gives up if it fails 5 times in a row right after starting. If the daemon crashes in native code, the Python stack of every thread is written to the log.
* **Disable automatic startup on boot:**
  ```bash
  systemctl --user disable ai-switchboard.service
  ```

*(Optional) You can add short aliases to your `~/.bashrc` for quick control:*
```bash
cat << 'EOF' >> ~/.bashrc
alias switchboard-stop='systemctl --user stop ai-switchboard.service && echo "Switchboard stopped."'
alias switchboard-start='systemctl --user start ai-switchboard.service && echo "Switchboard started."'
alias switchboard-restart='systemctl --user restart ai-switchboard.service && echo "Switchboard restarted."'
alias switchboard-log='journalctl --user -u ai-switchboard.service -f -n 100 -a -o cat'
alias switchboard-status='systemctl --user status ai-switchboard.service'
EOF
source ~/.bashrc
```


---

<a id="access"></a>
## 🌍 7. Accessing the Web GUI from Other Devices

By default the Web GUI can be opened from the device itself. The next sections explain how to open it from a smartphone or another computer on the same network, and how to reach it safely from outside your home.

### 📱 Accessing the Web GUI from a Smartphone (Same LAN or Tethering)
The Web GUI is a regular web page, so you can manage the switchboard directly from the **browser of the phone used for the calls**, or from **any other smartphone or tablet**, as long as the device running the assistant and the phone are on the **same local network** (home Wi-Fi/router) or connected through **tethering** (the phone's Wi-Fi hotspot, or USB tethering).

1. Start the GUI in LAN mode with `./my_gui.sh --lan` (or use the systemd service from *Automatic Startup on Boot*, which already does this).
2. Note the LAN IP address printed in the terminal (`[INFO] Open your PC browser and go to: ...`), or find it with `hostname -I`.
3. On the phone, open the browser and enter:
   ```
   http://<ip_lan>:8501
   ```
   For example: `http://192.168.1.50:8501`

> **Tethering note:** when the assistant's device is connected to a phone's hotspot, its IP address is assigned by that phone (usually in a range like `192.168.43.x` or `172.20.10.x`), so check it again with `hostname -I` every time you change network.

> ⚠️ **Security warning:** the Web GUI has **no login or password** and includes sensitive features (call recordings, transcripts, messages, API settings and remote server reboot). Only use it on networks you trust, and **never expose port 8501 to the Internet** (no router port forwarding). See [Security & Network Exposure](#security) for a comparison of the access methods and a router checklist. For remote access from outside your LAN, see *Remote Access from Anywhere* below.

### 🌍 Remote Access from Anywhere (Outside Your LAN)
To manage the switchboard while away from home (mobile data, work, travel) **never expose the GUI to the Internet** (no router port forwarding, no `tailscale funnel`): it has no password. There are two safe ways, pick the one that suits you:

| | **Option A — Private VPN (Tailscale / WireGuard)** | **Option B — Built-in Tor (quick alternative)** |
|---|---|---|
| Setup | Install the VPN on the switchboard and on each phone/PC | Switch it on in the Web GUI; install the Android app on the phone |
| Accounts / third parties | Tailscale account (or your own WireGuard server) | None — no account, no router configuration, no third-party service |
| Speed & reliability | Fast and stable | **Can be slow, and may occasionally fail** (Tor circuits take time to build) |
| Works with | Any browser, Android and iPhone | The Android app, or Tor Browser on a PC (see below) |

<a id="option-a-vpn"></a>
#### Option A — Private VPN with Tailscale
[Tailscale](https://tailscale.com) is the easiest VPN: free for personal use, no router configuration or port forwarding, and it works even behind CGNAT (common with mobile and fibre ISPs).

**On the switchboard device (PC / Orange Pi):**
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up          # opens a login link: sign in once with your account
tailscale ip -4            # shows the private IP, e.g. 100.101.102.103
```

**On your phone (Android or iPhone):**
1. Install the **Tailscale** app and sign in with the **same account**.
2. Turn the VPN switch on.
3. Open the phone browser and go to:
   ```
   http://<tailscale_ip>:8501
   ```
   (or use the device's MagicDNS name, e.g. `http://orangepi:8501`).

**Tips:**
* Use the browser's **"Add to Home screen"** to get an app-like icon that opens the GUI directly.
* Optional HTTPS inside your private network: `sudo tailscale serve --bg 8501` publishes the GUI only to your own devices at `https://<device>.<tailnet>.ts.net`.
* Alternatives: a self-hosted **WireGuard** server on your router, or any other VPN that gives your phone a private route to the switchboard device.

<a id="option-b-tor"></a>
#### Option B — Built-in Tor (private onion service, no third parties)
The switchboard can publish its Web GUI as a **private Tor onion service protected by an access key** (Tor "client authorization"): without the key nobody can even see that the service exists. It needs no account, no open ports and no router configuration, and it works behind CGNAT. The trade-off is speed: pages load slower than on a VPN, and a connection can occasionally fail and need a retry.

1. Install the two packages Tor access needs: run `./install_system_deps.sh --with-tor`, or `sudo apt install tor openssl` (Tor must be 0.4.9 or newer: check with `tor --version`). The switchboard uses its own private Tor instance, so you can disable the system-wide service with `sudo systemctl disable --now tor`.
2. Open the Web GUI and find the **Remote access (Tor)** panel. Press **▶️ Enable remote access** and wait until the status says **🟢 Active** (the first start can take a minute or two).
3. The onion address is shown with a **copy button**. Press **🔑 Show pairing code** to see the access key (also with a copy button), the full pairing link that joins both, and a QR code. **Keep them secret**: whoever has them can reach your panel.
4. Connect a device:
   * **Android phone → the [AI Switchboard app](#android-app)** (recommended): scan the QR code, or paste the onion address and the access key in the two boxes, or paste the full pairing link in the first box.
   * **PC → Tor Browser (desktop)**: open the onion address; Tor Browser asks for the access key. *(Tor Browser for Android and other mobile Tor browsers may not support access-key protected onion services — according to the Tor Project's issue tracker, Tor Browser for Android did not support them when this was written — so on Android use the app.)*
   * **iPhone:** there is no app for iOS. Use Option A (Tailscale has an iOS app) or your home network.
5. To cut remote access at any time, press **⏹️ Disable remote access** in the same panel.

> The switchboard also pushes nothing to any server: the Android app *polls* it through Tor (see below), so no Google/Firebase service is involved.


---

<a id="android-app"></a>
## 📱 8. Android App (AI Switchboard)

A small, free Android app that is the easiest way to reach your switchboard from **anywhere**: it opens the Web GUI through the Tor network built into the app and tells you when a caller leaves a message or a call has finished.

[**⬇️ Download the APK**](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/android/AI-Switchboard.apk) &nbsp;·&nbsp; Android 7.0 or newer &nbsp;·&nbsp; [Build it yourself](android/ANDROID_BUILD.md)

### Verify the download (optional)
The official APK (`android/AI-Switchboard.apk`, version 1.1.4) has this SHA-256: `452ff113f053dd5cc1ffa21b501c1e44d052b1e8b858dd7128e95e853b516d96`

> ⚠️ Use version **1.1.4 or newer**: version 1.1.2 and earlier carry Tor 0.4.8, which the Tor network no longer accepts since 28 October 2026, and version 1.1.3 carries a Tor that lacks later security fixes.

It is signed with a certificate (`CN=Antonio R.`) whose SHA-256 fingerprint is `d5a4c1db9733d27ade3c4054d771c049a716b86dbde1d2bc603f96297aa9fc42`; every future official version will carry the same certificate.

> 🛠️ Compare with `sha256sum` and `apksigner verify --print-certs` (`apksigner` is in the `build-tools/<version>/` folder of the Android SDK, usually not in your PATH: call it with its full path).

### Why it is worth installing
* 🔒 **Private by design.** The app talks **only to your own switchboard**, through the anonymous Tor network. It never contacts public servers or third-party services of its own: **no analytics, no ads, no trackers, no accounts, no Google or Firebase push service.** The connection is end-to-end encrypted and protected by an access key, and the app refuses to load any address other than your switchboard's.
* 🗄️ **It keeps almost nothing.** The only thing it stores is your pairing key, encrypted with the Android Keystore and excluded from Android backups, plus its own settings. Calls, recordings and messages stay on your switchboard; the panel you see is just a window onto it (like any browser, the phone may cache the pages it shows).
* 🔔 **Notifications without Google.** Because Tor is private, the app cannot receive instant pushes from a server; it *asks* your switchboard instead, and you choose how often in **Settings**: **Power saving** (about every 15 minutes, Android's minimum for background work; lowest battery use, no permanent notification), **Balanced** (every 2, 5 or 10 minutes) or **Instant** (keeps one connection open for near-immediate alerts; highest battery use). Balanced and Instant show a permanent notification, because Android requires it for background services. You can also set a **schedule** with one mode for the day and another for the night (including *Off*). Android can delay the checks in Doze or battery saver. Instant mode works best with the latest switchboard version: with an older one the app notices that the switchboard does not hold requests open and checks about every 15 seconds instead. You are notified of **new caller messages** and **finished calls with their AI summary**. SPAM and blocked calls are not notified, and a call that left a message produces a single notification. On the lock screen only a generic text is shown; the content appears once you unlock. The first time you switch notifications on, old items are not sent.
* 🆓 **Free and open source (GPL v3).** The *About* button shows the version, the license notice and the licenses of the components it uses.


### 📸 Android App Screenshots

![Android Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/mobile_app1.jpg)
![Android Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/mobile_app2.jpg)
![Android Screenshot](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/mobile_app3.jpg)

### Installing the App
1. On your phone, open the [APK link](https://github.com/antor44/AI-Bluetooth-Phone-Assistant/raw/main/android/AI-Switchboard.apk) (or download it on a PC and copy it over) and open the downloaded file.
2. Android will ask you to allow installing apps from this source (**"Install unknown apps"** for your browser or file manager). Allow it **only for that app**, then go back and tap **Install**. The app is not distributed through Google Play, so Google Play Protect may warn about an unknown developer: tap *More details → Install anyway*.
3. Open the app. When it asks for permission to show **notifications**, accept (Android 13+).
4. On the switchboard, enable **Remote access (Tor)** and press **Show pairing code** (see [Option B](#option-b-tor)).
5. In the app, **scan the QR code**, or paste the pairing text. The GUI shows the onion address and the access key separately: paste the onion address in the first box and the key in the second, or paste the full pairing link in the first box only.
6. Wait while it says *Connecting through Tor…* (the first connection can take 1–3 minutes; if it seems stuck, press **Refresh**). Then your Web GUI appears. Switch **Notifications** on if you want alerts.

### Using the app
* **↻ Refresh:** reloads the page. If the page is not showing, or the connection is stuck, it cancels the attempt and restarts the Tor connection from scratch.
* **⚙️ Settings:** notifications, how often to check, the day/night schedule, the *Allow background activity* button, *About* and *Unpair*.
* **⏻ Close:** stops the background checks, the permanent notification and Tor, and closes the app completely. Your pairing and settings are kept: when you open the app again, it resumes the checks as you had configured them. After a restart of the phone the background checks also start again by themselves.
* **Unpair:** forgets the pairing, switches the notifications off and closes the app.

### 🔍 About the QR scanner (optional)
Scanning the QR code is optional and uses Google's *code scanner*, a component of Google Play services. Images are processed on your device and the app only receives the resulting text. It requires Google Play services, which may download the scanner module the first time you use it. If you prefer not to use it, simply paste the onion address and key manually: the rest of the app never talks to Google.

### Troubleshooting
| Problem | What to do |
|---|---|
| "App not installed" / the file will not open | Allow *Install unknown apps* for the app you used to open the APK. Android 7–8 has a single "Unknown sources" switch in Security settings. |
| Play Protect warns about an unknown developer | Expected for apps outside Google Play: *More details → Install anyway*. You can compare the file's SHA-256 with the one published in the release. |
| The app closes, or stays at about 30% on *Connecting through Tor…* | Your app is version 1.1.2 or older, which carries Tor 0.4.8. The Tor network stopped accepting it on 28 October 2026. Install version 1.1.4 or newer (same signing certificate, so it installs over the old one). If it still happens, check that the Tor of the switchboard is 0.4.9 or newer (`tor --version`). |
| Stuck on *Connecting through Tor…* | The first connection takes 1–3 minutes. If it seems stuck, press **Refresh** (↻) or **Retry**: both cancel the attempt and restart Tor from scratch. Check that the switchboard is on, has Internet, and that its Tor panel says **🟢 Active**. Some networks block Tor: try another Wi-Fi or mobile data. |
| *Cannot reach the switchboard* | The switchboard is off, offline, or remote access is disabled. |
| *The WebView … does not support the required proxy feature* | Update **Android System WebView** (and Chrome) in Google Play, or on devices without Google Play update the WebView component by the vendor's means. |
| *Invalid pairing data* | Paste the onion address (56 characters + `.onion`) and the key (52 characters) in the right boxes, or the full `aiphone://pair?…` link. Do not add spaces or quotes. |
| No notifications | Allow notifications for the app in Android settings; set the app's battery usage to **Unrestricted / Not optimised**; on Xiaomi, Huawei, Oppo, Samsung and similar, allow *autostart* / *background activity* and lock the app in recent apps. In *Power saving* mode checks happen about every 15 minutes, possibly later in Doze or battery saver; choose *Balanced* or *Instant* in the app's Settings for faster alerts. |
| No permanent notification in *Power saving* mode | Intended. Only *Balanced* and *Instant* use a background service, and Android requires a permanent notification for it. *Power saving* uses Android's own scheduler instead, which is why it uses less battery. |
| I want to stop the app completely | Use the **⏻ Close** button on the main screen. Pairing and settings are kept. |
| Notifications appear with a generic text | That is intended on the lock screen; unlock the phone to read them. |
| The panel is slow | Normal with Tor. For a faster connection use Option A (VPN). |
| After reinstalling or changing phone | Pair again: the key is deliberately not backed up. |


---

<a id="security"></a>
## 🔐 9. Security & Network Exposure

The startup script automatically selects the access mode for convenience: it uses `--local` when a desktop environment is detected, and `--lan` when running without one (for example, on a headless Orange Pi). LAN mode is more convenient on headless systems because it allows access from other devices on the local network.

> ⚠️ **Warnings**
> 
> The Web GUI (port 8501) has **no login or password** by default. Whoever can open it can listen to call recordings, read transcripts and messages, change the settings (including the API settings) and reboot the device. So its security depends on **who can reach that port**, and that is decided by how you launch it and how you connect to it:
>
> * **Keep the Linux system where you installed the switchboard, and other PC and phone software you use, up to date.** The recommended Ubuntu 24.04 version still receives security updates regularly; you must update it with `sudo apt update` and `sudo apt upgrade` .
> * **Neither the switchboard code nor Streamlit opens router ports or uses uPnP.**  However, disabling UPnP is recommended as a general precaution, as other programs and devices may use it.
> * **Never expose port 8501 to the Internet.** No router port forwarding, no `tailscale funnel`, no DMZ / "exposed host".
> * **LAN mode is plain HTTP.** Nothing is encrypted on your Wi-Fi, and anyone connected to the same network (guests, smart-home gadgets, an infected computer) can open the panel without a password.
> * **Check how it is launched.** The systemd service of this README starts the Web GUI with `--lan`, and `./my_gui.sh` without arguments from a plain SSH session also opens it to your whole network (see [the exposure table in *Running the Switchboard*](#gui-exposure)). Use `--local` if you do not need that.
> * **Do not forward the SSH port to the Internet** unless SSH itself is hardened (key login, no weak passwords). Otherwise the weak point moves from the panel to SSH.


### How safe is each way of access?

| Way of access | Who can reach the panel | Security for a normal user | Notes |
| :--- | :--- | :--- | :--- |
| **Local only** (`./my_gui.sh --local`, or the default on a desktop session) | Only the device itself | 🟢 **Very high** | Nothing is published on the network. |
| **SSH tunnel** (`--local` + `ssh -L 8501:localhost:8501 <user>@<YOUR_DEVICE_IP>`) | Only whoever can log in to the device by SSH | 🟢 **Very high** | Encrypted. It is as strong as your SSH login: use keys or a strong password. |
| **Private VPN** (Tailscale / WireGuard, see [Option A](#option-a-vpn)) | Only the devices signed in to your VPN | 🟢 **Very high** | Encrypted and works from anywhere. Protect the VPN account (two-factor login if available). |
| **Built-in Tor** (see [Option B](#option-b-tor)) | Only devices with the onion address and the access key | 🟢 **High** | Encrypted, no open ports and no third-party accounts. Without the access key, nobody can access the panel, even if they know the onion address. Keep the access key and pairing link secret. It also works with `--local`: Tor reaches the panel through `127.0.0.1`, so the panel does not need to be opened to your network. However, it is slower than a VPN, and security also depends on the versions of the Tor libraries used by the server, relays, and clients. |
| **LAN mode** (`--lan`, systemd service) | Devices that can reach the service on your local network | 🟡 **Depends on your network** | No password and no encryption. More convenient, but other devices and programs on the same LAN may be able to access the panel. Use it only on a network you trust, and check that your router does not expose the device to the Internet. |
| **LAN mode + Internet exposure** (port forwarding, UPnP mappings created by other programs, DMZ / exposed host, or publicly reachable IPv6) | **Potentially anyone on the Internet** | 🔴 **Unsafe** | Your recordings, messages and settings may be accessible to unauthorized users. Never expose the service directly to the Internet. |

> ⚠️ **In short:**
>
>  LAN mode is more convenient, but that convenience comes at the cost of increased risk from other devices and programs on the same network. Choose it only if you accept that trade-off.
>
>  If you do not need to access the panel from other devices on your local network, the safest simple setup is `--local`. For remote access, use an SSH tunnel, a properly configured private VPN, or the built-in Tor option.

### Router checklist (important in LAN mode)

Listening on `0.0.0.0` means accepting connections through the device's network interfaces. It does **not** publish the service to the Internet by itself. The risk arises if the router or network configuration allows incoming Internet traffic to reach the service.

Check that:

* There is **no port forwarding / virtual server / NAT rule** from the router to the device's IP address for port 8501.
* **UPnP is turned off**, so other programs and devices cannot automatically open ports on the router.
* There is **no DMZ / "exposed host" / "default server"** pointing to the device.
* If your router provides **public IPv6 addresses**, its IPv6 firewall blocks unsolicited incoming connections.

**Quick test:** disconnect your phone from Wi-Fi and use mobile data to open `http://<your public IP address>:8501`. The panel must **not** load. Your public IP address is shown by any "what is my IP" website.

If it does not load, that is a useful check, but it does not replace the router checklist. Some Internet providers use CGNAT for all customers, some only for certain customers, and some can change whether a connection uses CGNAT. Therefore, a failed test does not by itself prove that your router is correctly configured.

### Optional: firewall on the device (LAN mode)

You can use UFW to restrict access to the panel to your local network, even if the router configuration changes. Run these commands **on the switchboard device** (PC or Orange Pi), replacing `192.168.1.0/24` with your own LAN subnet, which you can find using `ip route`.

First, check the existing firewall rules with `sudo ufw status`. If you manage the device over SSH, make sure SSH access is allowed before enabling UFW.

```bash
sudo ufw allow from 192.168.1.0/24 to any port 8501 proto tcp
sudo ufw deny 8501/tcp
sudo ufw enable
```

* The first rule allows devices on your LAN to access the panel; the second blocks other incoming connections to port 8501.
* If you use Tailscale, add `sudo ufw allow in on tailscale0 to any port 8501 proto tcp` before the deny rule if you also want VPN devices to access the panel.
* If you connect over SSH, make sure the relevant SSH port is allowed before enabling UFW, or you could lose access to the device.

### Optional: a password inside your network

The panel has no built-in login. If you want to protect it with a password, you can put a reverse proxy with **Basic Authentication** (for example, Caddy or nginx) in front of it and run the panel with `--local`, so it only accepts local connections and the proxy provides access to other devices.

Basic Authentication prompts the browser for a username and password, which the browser may retain for the current session. **Important:** over plain HTTP, Basic Authentication does not encrypt credentials in transit. For protection against interception, use HTTPS or access the panel through an SSH tunnel or a properly configured VPN.


---

<a id="user-manual"></a>
## 📖 10. User Manual

Day-to-day usage notes, explanations and tuning tips. The defaults work well in most cases, so you can come back to this section only when you need it.

<a id="bt-status"></a>
### 🔋 Bluetooth Status & Phone Battery in the Web GUI
The panel shows one of these states: **Connected**, **Connected - call profile not ready** (BlueZ reports the phone as connected but the oFono modem that carries the calls does not exist yet), **Disconnected (reconnecting automatically)**, **No paired phone found** or **Unknown**. *Unknown* appears when the switchboard is offline or the Bluetooth state has not been refreshed for a minute. Every state change is printed in the console.

**Link check when the switchboard starts or is resumed.** Pressing *Resume Switchboard* (or starting the daemon) does not just wait for the next automatic attempt: the switchboard forgets the waiting time of the earlier failed attempts, reconnects the phone at once and checks, for up to 25 seconds, that it ends up *Connected* with its call profile ready. If it does not, it repeats the steps of a clean start (it powers on the oFono modems again, trusts the paired devices and restarts the audio services, unless a call is in progress) and checks once more. The *Last event* line of the panel shows *Retrying like a clean start*, *Link recovered* or *The link could not be recovered*, and the console tells the same. If it still fails, the watchdog keeps trying as always.

The battery is read from BlueZ when the phone reports an exact percentage, otherwise from the oFono handsfree level (0–5, shown in steps of 20 %). Phones report it coarsely and with delay, so it can differ by a few points from the number on the phone. If the phone does not report it, the panel shows *not reported*; the console prints once the properties that oFono exposes (`oFono Handsfree properties: …`).

<a id="personality-language"></a>
### 🧠 Assistant Personality, Tuning & Languages

> 💡 **TIP: add a new language quickly with an AI assistant**
> 
> Upload this `README.md` together with the 3 JSON files (`assistant.json`, `gui.json` and `spam.json`) from one of the existing language folders (`en-US` or `es-ES`) to an AI chat assistant such as Claude, ChatGPT or Google Gemini, and ask it to translate them into the language you want, following the instructions in this README.
>
> Save the 3 resulting JSON files in a new subdirectory inside `languages/`, named after the new language code. For example: French (`fr-FR`), German (`de-DE`), Portuguese (`pt-PT`), Catalan (`ca-ES`) or British English (`en-GB`).
>
> You can also ask the AI to improve, modify or adapt the words and prompts in the JSON files to a particular regional slang or speaking style.
>
> **SPAM lookup servers:** the online services used to check numbers depend on the country. The URLs that come in `spam.json` are the ones of the country of that language, so if you use the switchboard in a different country you must change them. Ask the AI for the most widely used services, or those with the largest number database, for your country or region, and then test them yourself. A global or country-specific service may not work in another country, even when the base URL is valid. Once installed, the URLs can also be edited in the Web GUI (*Network SPAM Protection*).

> 🌐🗣️ **Tip: make the secretary speak a language that has no folder**
> 
>Only the languages that have a folder in `languages/` are fully supported. However, for other languages (for example, German, French, Catalan, Basque, Yiddish, Chinese, or Japanese), you may not necessarily need to create a folder: add to her instructions a sentence such as `Always speak to the caller in German.` It can go in the general instructions, in the instructions of one phone number (with wildcards too) or in the instructions of a category. With that sentence she says the initial greeting and speaks in that language. *Multilanguage* does **not** have to be switched on, but with it off unpredictable behavior and errors are more likely: the language rules of the prompt and the language code still push her towards the system language, and the filters of the daemon can discard what the caller says in another language or script (see the limits below). For the most reliable result, switch *Multilanguage* on as well (Web GUI → Identity).
> Limits: the word lists for goodbyes and waits do not exist for that language, so hang-up detection relies on Gemini's own decision and on the text model's vote and can be less reliable; the texts of the system and the summaries stay in the system language; and it is not guaranteed for every language or in every call.

*   **Language & Accent:** The author is not a native English speaker. The prompts and default interactions were originally heavily tuned for **Spanish** and optimized for a personal assistant role handling specific edge cases. Each language file starts with a **voice and accent profile** and can define an explicit `speech_language_code` (BCP-47, e.g., `es-ES`) for use by other parts of the application. However, Gemini Live does not use this language code to determine the language it speaks. See [Voice & Language Configuration](#voice-language-config) below for further details. Accent drift cannot be fully eliminated with Gemini 3.8 Live; if it persists, try another voice (see [Choosing the Voice of the Secretary](#voice-choice)).
*   **GUI Personality Changes:** You can radically change the secretary's personality through the GUI (e.g., by modifying its instructions, strictness, or tone), including on a per-phone-number basis. These are initial instructions for the Gemini Live AI, which are added to the default prompts. Keep in mind that significant personality changes may affect the reliability of structural commands. Additional instructions or personality changes may also affect the assistant's reliability and even alter its voice characteristics (e.g., causing it to switch from a female to a male voice). To avoid errors, write clear and concise instructions, avoid contradictory behavioral requirements, and stay away from ambiguous wording and gender-specific terms. Also, avoid describing the caller: their phone number is already available, so there is no need to provide additional information about them. Finally, test your instructions by making a call yourself from another mobile phone. If you are testing instructions configured for a specific phone number, make sure to configure that number with the same instructions first.
*   **Owner & Assistant Fields:** *Owner type* changes one word of the instructions ("a private / professional / business mobile number of …"). *Activity or situation description* is added to the instructions as it is, so the assistant knows who you are and how to treat callers. *Expected types of calls* is added right after it under its own heading and tells which calls are normal and what to do with each one. *Extra instructions / personality* goes at the very end and weighs the most. Example for a private person: activity *"This is my personal mobile. I work in an office from 8 to 3 and cannot answer then. Take the message and a number to call back."*, expected calls *"Family and friends, couriers, medical appointments, the garage, the bank. Salespeople and surveys: say goodbye politely and give no data."* Example for a small business: activity *"Car repair shop open Monday to Friday, 9 to 2 and 4 to 7. The owner is working and cannot answer. Never give prices over the phone."*, expected calls *"Customers asking for an appointment (note plate, model and problem), customers asking if their car is ready, parts suppliers, insurers. A breakdown on the road is urgent: note it as urgent."* Do not write surnames, addresses or other private data you do not want the assistant to know.
*   **Category Instructions:** every category (Doctors, Lawyers, Mechanic/Dentist, Couriers…) has an editable *instructions* text. The texts of all categories are **always** added to the assistant's instructions when a call starts; the keywords of a category do not decide that (they still extend the attention time and choose the memory). When the calling number belongs to a category **through its contact rule tag** (including a tag inherited from the most specific matching wildcard of the same type when an exact rule has an empty tag), the category's full instructions are also placed at the end of the prompt with explicit priority over conflicting general rules (including language), right before any custom rule of the number itself, and its *Dynamic wait seconds* apply from the start of the call. Tags assigned by the AI to previous calls are **never** used for this. You can write `{boss_name}` and `{assistant_name}` in them. The default **Couriers** category carries the rule that the assistant says the owner is not available and never allows leaving the package with a neighbour. To allow it (with a neighbour or at a known nearby shop), edit that text. The workshop/business rule is in the *Mechanic/Dentist* category. *Load Defaults* restores the default texts. **The order of the categories is their priority:** when a call fits several categories, the first one in the list decides the memory, the greeting and the waiting time, and the instructions sent to the assistant start with a sentence (`category_rules_conflict_note` in `assistant.json`) saying that, if two categories contradict each other, the one listed first prevails. Move a category with the arrows ▲ ▼ inside its box: the new order is saved at once, together with what you had typed and any pending number/wildcard selections. Unlike the general settings above (which save automatically), edits inside categories are only saved when you press **Save Configuration** (the panel shows a warning banner when there are unsaved changes). As with any instruction given to an AI, the priority between conflicting instructions cannot be guaranteed in every call.
*   **Localization:** Duplicate the `en-US` or `es-ES` folder inside the `languages` directory and translate the text values of its three files (`assistant.json`, `gui.json` and `spam.json`). **Do not change the keys**, and keep every `{placeholder}` (such as `{boss_name}`, `{category_rules}` or `{identification_rule}`) exactly as it is. Always copy **all** the keys of the English or Spanish files: missing keys can cause incomplete texts or unexpected behavior. For a new language also adapt:
    * `assistant.json`: the voice and accent profile at the top of `system_instruction`, `speech_language_code`, `voice_names` and the word lists inside `words` (for example `cut_words`, `goodbye_veto_words`, `goodbye_meta_words`, `assistant_placeholder_phrases`). `greeting_farewell_words` holds the expressions that are both a greeting and a farewell (such as “buenas noches” or “good night”): they count as a farewell only after the assistant's greeting and when the sentence does not go on with a question, so a greeting is never taken for a goodbye. The keys of `owner_type_mappings` and `role_mappings` must be the same words as `owner_types` and `gender_types` in `gui.json` (the first gender is the female one). Also translate: `main_language_name` (the name of the language, written in that language: it is used by the translation), `category_rules_conflict_note`, `caller_category_note` (keep `{category}` and `{rules}`), `inline_prompts.translation_prompt` (keep `{language}` and `{items}`), `inline_prompts.hangup_ignored_note`, `inline_prompts.noise_warning` (keep `{phrase}`), `inline_prompts.noise_warning_phrase` (the sentence the secretary says about the sound) and `words.noise_warning_logged`.
    * `spam.json`: `home_country_code` and `home_national_length` (numbering plan of your country) and `providers`, the SPAM lookup URLs, which accept the placeholders `{number}`, `{national}` (number without country code) and `{e164}` (full international number). The services are country-specific: change `home_country_code`, `home_national_length` and the `providers` if your country is not the one of the language you are translating or using.
    * `gui.json`: in `ui_text_model_notes` the keys are model names taken from `defaults.json` (translate only the sentences). In `voice_tones` and `voice_pitches` the keys are the English tone and pitch words of the voice list in `defaults.json` (translate only the values; a word left out is shown in English). `default_assistant_names` holds the default name of the secretary for each gender (`female` and `male`). Also translate `ui_cat_manual_save_notice` and `ui_cat_unsaved_warning`. `defaults.json` itself is not translated and is shared by every language.
*   **Known limits with other languages:** (1) The noise filter of the daemon (`is_valid_text`) discards text written in Chinese, Japanese or Korean characters as if it were Bluetooth static, so a caller speaking those languages gets no answer (unless *Multilanguage* mode is on: it switches that filter off, see the tip below). (2) Arabic and Hebrew (right to left) are stored and processed correctly, but many Linux terminals and the Web GUI logs can show mixed text misaligned.

#### Recommended Operating Profile
For a balanced default experience, the recommended profile is:
*   Concise and neutral tone
*   Inbound-call focused
*   Limited to call handling, message capture, hold management, and basic classification
*   Resistant to oversharing personal or schedule details

A more expressive or conversational personality sounds nicer, but may reduce reliability for structural commands during real calls.

For the audio, echo and voice-detection settings (answer speed, hold mode, transcript quality) see the [Audio, Echo & Voice Detection Tuning Guide](#audio-tuning-guide).

<a id="voice-language-config"></a>
#### Voice & Language Configuration
The voice of the secretary is chosen in the Web GUI (see [Choosing the Voice of the Secretary](#voice-choice)). The language-related settings are configured in each language's `assistant.json` file:
* **`voice_names`:** Sets the female and male voices used by Gemini Live when the Web GUI menu *Assistant voice* is on *Voice of the gender* (by default, `Aoede` for female and `Charon` for male). You can change them to any voice of that gender in the lists of [Choosing the Voice of the Secretary](#voice-choice).
* **`speech_language_code`:** Defines a language code (BCP-47, such as `es-ES` or `en-US`) that can be used by other parts of the application. **Gemini Live does not use this setting to determine or control the language it speaks.** Leaving it empty (`""`) does not itself enable automatic language detection in Gemini Live.
* **Multilanguage mode (Web GUI → Identity):** with *Multilanguage: answer in the language of the caller* on, the secretary starts the call in the system language and answers in the language of the caller, with the same voice and name. The box *Allowed languages* decides which ones: with codes such as `en-US, fr-FR` she only switches to those (and keeps the system language for any other); left blank, she speaks any language. With the mode off nothing changes: she only speaks the system language. When it is on:
    * `speech_language_code` is not sent, so the voice is not tied to one language.
    * The language rules of the prompt that force the system language are replaced, only for that call, by the sentences of `bilingual_overrides` in each language's `assistant.json` (the file itself is not modified), and the text `bilingual_instruction_any` or `bilingual_instruction_listed` is placed at the top of her instructions. If a custom language file no longer contains one of those sentences, the console says so.
    * Live transcription takes the allowed languages as a hint (blank: Google detects it) and Whisper.cpp detects the language by itself. The filter that discarded text in another script is switched off, so callers speaking Arabic, Chinese or Hebrew are transcribed.
    * The word lists used to recognise goodbyes, waits and the caller's replies (the `words` section of `assistant.json`) are also merged from the allowed languages, taking each one from its own language folder (all the installed languages if the box is blank); nothing is added to the main language file. The `foreign_noise` list is not used in this mode, because a word in another language is real speech then. Texts of the system (such as *Call successfully finished*) stay in the system language. A language without folder relies on Gemini's own hang-up decision and on the text model's vote.
    * The summaries and the SPAM analysis stay in the system language. When the caller spoke another language, the messages saved for you and the transcript are translated into the system language at the end of the call (next point).
    * **Translation into the main language (Web GUI → Identity, *Translate calls in other languages into the main language*, on by default):** at the end of the call the analysis notes the language the caller spoke. If it is not the system language, one extra request to the text model translates the lines of the conversation (both sides) and the messages. The messages are saved translated and the original is kept under them, in small letters. The transcript is shown in reading mode as two columns, original and translation; when you edit phrases, only the original is edited, and a phrase you change loses its translation. If every word of the call was in the system language, no request is made. If the text model fails or its daily quota is used up, the originals stay as they were. The translation is made by an AI and may contain mistakes; the call memory keeps using the original text. The Android app receives the translated message. A message is first saved as the secretary wrote it, so an alert that arrives while the call is still going on may show the original.
* **Known Gemini Live voice limitation:** The accent and pitch/tone of the voice may occasionally drift during a call. This was observed with **Gemini 3.8 Live** and is especially noticeable with the **female voice in Spanish**. Whether Gemini 4 Live behaves the same has not been checked yet.
* **Gemini Live may occasionally not answer:** in some calls the model stays silent for several seconds after a sentence of the caller that the server did transcribe, most often with very short ones such as "No.". The switchboard then asks "are you still there?" after 12 s, as it does with any silence. It is intermittent, it is not caused by the noise, and it was seen with both Gemini 4 Live and Gemini 3.8 Live, so changing the voice model does not remove it.

<a id="voice-choice"></a>
#### Choosing the Voice of the Secretary

In the Web GUI, **Identity** section, under *Assistant gender*, there is the menu **Assistant voice**. It lets you pick the voice the secretary uses on the phone among the 30 prebuilt voices listed in `defaults.json` (their gender was checked with Gemini 3.8 Live; Gemini 4 Live also offers over 2,000 more voices, which are not listed yet).

* **Only the voices of the gender you chose:** with *Assistant gender* on female the menu lists the 13 female voices, and on male the 17 male voices. The first option, **Voice of the gender**, is what you had until now: the female or male voice defined for your language in `voice_names` (the menu shows its name, for example *Voice of the gender (Aoede)*). Each voice is followed, in brackets, by its tone and its pitch, for example *Kore (firm, middle pitch)*. The complete lists are in the tables below.
* **Nothing changes until you pick one:** a new installation and every update start on *Voice of the gender*.
* **One voice for each gender and each language:** the voice you pick is saved in the database for that gender in that language, so the female and the male secretary can each have a different voice, and every language has its own. When you change the gender, or the system language, the voice saved for that gender in that language is loaded again (or *Voice of the gender* if you never picked one). The voice is the same for every call (not per number or per category). It applies from the next call: the call in progress keeps its voice, and you do not need to restart the switchboard. To go back to the previous behaviour, choose *Voice of the gender* again.
* **Test voice:** the button *Test voice* under the menu makes the selected voice say the general initial greeting written in the Web GUI (the default greeting if it is empty), with the accent of the language and the same Gemini Live model of the calls, and plays it in the browser. Each test is a short request that uses a little quota (it appears in the Models panel) and needs the Gemini API key in the environment of the Web GUI, like the other AI functions. The test always says the greeting word for word, so it is a good way to compare voices, but it is not a whole call: the real conversation also has the instructions and the accent profile of the secretary.
* **If you change the gender:** the menu shows the voices of the new gender and loads the voice saved for it. The name changes too (see below), and under the menu there is a reminder to review the initial greeting. The secretary has the same gender and the same voice during the whole call: they are read when the call starts, so the language the caller speaks never changes them. The only thing saved per language is the gender of the system language: if you switch the system language in the Web GUI and that language has the other gender saved, the secretary uses the voice of that gender and the console shows a warning.
* **One name for each gender:** when you change *Assistant gender* the name of the secretary changes to the one you saved for that gender. The name you had typed for the gender you leave is kept, so going back brings it back. If you never typed a name for that gender, the default name of the language is used (`default_assistant_names` in the `gui.json` of each language). *Load Defaults*, in the language change window, also forgets the names and the voices saved for each gender.
* **Check the initial greeting after changing the gender:** the greeting is not changed automatically. If it talks about "the secretary" or uses words of the previous gender, edit it in *Exact Initial Greeting*; the Web GUI shows a warning about it under the gender menu.
* **Where the lists come from:** Google publishes the 30 voices with a female or male label and one word for the tone ([Gemini text-to-speech voices](https://firebase.google.com/docs/ai-logic/generate-speech)). The author listened to all of them in Gemini 3.8 Live, and the lists below follow what is heard. They agree with Google's labels except for **Pulcherrima**, which Google labels female and is heard as male. The tone word is Google's, and in several voices it does not match what is heard. The pitch (lower, lower-middle, middle or higher) comes from a table published by a third party that could not be tied to a Google document, so take it only as a guide.
* **The result changes from one voice to another:** the accent, the drift of the voice described above and the tendency to interrupt the caller are not the same in every voice, and they also depend on the language. Test each voice by calling from another phone before relying on it. If a voice drifts or interrupts, try another one or go back to *Voice of the gender*.
* **Which voice was used:** at the start of every call the console prints a `[Voice]` line with the voice and whether it was picked in the Web GUI or comes from the gender.
* **If a saved voice is not valid:** when it is no longer in the list, or it belongs to the other gender, the secretary uses the voice of the gender and the console shows a warning.
* **If Google adds voices or you disagree with a label:** the list is not inside the program: it is in `defaults.json`, section `voices`, key `options`. Each entry has `id` (the exact name Google gives), `gender` (`female` or `male`, the same words as in `voice_names`), `tone` and `pitch`. Change `gender` to list a voice under the other gender; an entry without `gender` is listed for both. To show the tone and pitch words in your language, add them to `voice_tones` and `voice_pitches` in the `gui.json` of that language; without them the English word is shown. The classification was made on 2026-11-30.

**Female voices (13)**

| Voice | Tone | Pitch |
|---|---|---|
| Achernar | Soft | Higher |
| Aoede | Breezy | Middle |
| Autonoe | Bright | Middle |
| Callirrhoe | Easy-going | Middle |
| Despina | Smooth | Middle |
| Erinome | Clear | Middle |
| Gacrux | Mature | Middle |
| Kore | Firm | Middle |
| Laomedeia | Upbeat | Higher |
| Leda | Youthful | Higher |
| Sulafat | Warm | Middle |
| Vindemiatrix | Gentle | Middle |
| Zephyr | Bright | Higher |

**Male voices (17)**

| Voice | Tone | Pitch |
|---|---|---|
| Achird | Friendly | Lower middle |
| Algenib | Gravelly | Lower |
| Algieba | Smooth | Lower |
| Alnilam | Firm | Lower middle |
| Charon | Informative | Lower |
| Enceladus | Breathy | Lower |
| Fenrir | Excitable | Lower middle |
| Iapetus | Clear | Lower middle |
| Orus | Firm | Lower middle |
| Puck | Upbeat | Middle |
| Pulcherrima | Forward | Middle |
| Rasalgethi | Informative | Middle |
| Sadachbia | Lively | Lower |
| Sadaltager | Knowledgeable | Middle |
| Schedar | Even | Lower middle |
| Umbriel | Easy-going | Lower middle |
| Zubenelgenubi | Casual | Lower middle |

#### Multi-Language Compatibility & Script Limitations

While the application is structurally designed to support translation locales via JSON files, there are technical limitations in the current codebase regarding non-Latin scripts, Asian languages, and Right-to-Left (RTL) languages:

##### 1. Hardcoded Character Filtering (CJK Languages)
At the code level, the daemon employs a regex-based noise filter in the `is_valid_text` function to discard transcription artifacts caused by Bluetooth static. This filter explicitly blocks character ranges for:
- Chinese (Kanji/Hanzi: `\u4e00-\u9fff`)
- Japanese (Hiragana/Katakana: `\u3040-\u30ff`)
- Korean (Hangul: `\uac00-\ud7a3` / `\u1100-\u11ff`)

If a caller speaks in Chinese, Japanese, or Korean, the daemon will classify the input as noise and produce no response (this filter is switched off when *Multilanguage* mode is on).

##### 2. Right-to-Left (RTL) Languages (Arabic, Hebrew)
Although SQLite and the Gemini API natively process UTF-8 encoded Arabic and Hebrew text, most standard Linux terminal emulators and Streamlit layout renderers do not natively support complex bidirectional text mixing. Expect visual alignment issues in live terminal logs and Web GUI logs.

<a id="call-memory"></a>
### 🧠 Call Memory, Summaries & Limits

**Summary and memory are two different things:**

* **AI summary:** a short text the AI writes after each call, together with its category. It is saved in the call log next to the transcript. If the AI model is temporarily overloaded (error 503), the analysis is tried again after 5 and 20 seconds.
* **Call memory:** what the secretary is told about earlier calls when a new call starts. It is built from the summaries of those calls (default) or from their conversations (option), always within the limits below. Without memory, every call is new for her.

**When she uses it:** only when the caller asks about earlier calls; she never brings them up on her own. When the memory comes from the caller's own phone number she can tell what was discussed, answering only with what is written. The memory by category and the general one hold calls of other people, so there she stays reserved.

**Where it is set:** in the Web GUI, section *Call Memory & Category Rules*. Each call uses the first level that applies:

1. **Rule of the number** (contact or wildcard): *Inherit*, *No memory for this number* or *Custom limits* (calls and max age; the boxes only count with *Custom limits*).
2. **Rule of its category:** its own calls, max age and characters (0 = general value).
   *Which numbers are in a category:* the link between a contact and a category is the contact's tag (the first category whose name or keywords appear in the tag). In each category, *Numbers and wildcards of this category* lets you choose several contacts and wildcard rules at once; when you press *Save Category Config* they get the name of the category as their tag (keeping their icon). If you remove one, it loses its tag only when the tag was exactly this category; if its tag has other text or it matches through the keywords, it stays, and you are told so.
3. **Default:** earlier calls of the same number with the general limits. With the default of 0 calls to remember there is no memory until you raise it or give a number or a category its own calls.

The *Memory Scope* selector can also limit everything to one level (only categories, only numbers, only global) or switch the memory off. The *global* scope shares summaries of all non-SPAM calls: an unknown caller could try to ask about other callers.

#### Limits

| Setting | Range | Default | What it does |
| :--- | :--- | :--- | :--- |
| **Calls to remember** | 0–20 | 0 (no memory) | Only the most recent calls are used. With 0 there is no memory, unless the rule of a number or of a category sets its own calls. |
| **Max age (days)** | 1–365 | 30 | Older calls are never used. |
| **Max characters** | 500–12000 | 2500 | Total size of the whole memory, all calls together. |
| **Detail of each remembered call** | Summary only / Full conversation | Summary only | What is sent for each call. |
| **Max characters per call** | 300–6000 | 1500 | Only with *Full conversation*. |

**What happens when a limit is exceeded:**

* **More calls than allowed, or older than the max age:** the extra and the old ones are left out.
* **Total characters:** calls are added from the most recent to the oldest. When the next one does not fit, it and all the older ones are left out. This limit never cuts a call in the middle.
* **Summary only:** each call is sent as its summary. If the most recent call is very short (about 350 characters or less), its conversation is sent whole. A call without summary is sent as the first 450 characters of its conversation.
* **Full conversation** (only the memory of the same phone number; category and general always use summaries): each call is sent whole if it fits in *Max characters per call*. If it is longer, the summary and the beginning of the conversation are sent, cut at that limit: what was said later in the call is only in the summary. The limit per call never exceeds *Max characters*.
* Calls still in progress, calls blocked by a rule and calls without text are never remembered.

> ⚠️ **Full conversations cost more.** They make the instructions of every call much longer: they can use a lot more of your Gemini quota (or cost more on the paid plan) and slow down limited devices such as an Orange Pi Zero 3. If you use them, raise *Max characters* so the calls fit (about *calls to remember* × *max characters per call*, plus a little for each call's header and summary).

**Check what was loaded:** at the start of every call the console says how many earlier calls were added to the instructions and how many characters they use, or that none was found. With [debug traces](#debug-traces) the same data is saved in the `memory_context` event.


<a id="contact-rules"></a>
### 🛡️ Contact Rules, SPAM Filtering & Call-Log Labels

* **🏷️ Call Log Labels That Follow Your Rules:** The **custom tag** and the **note** of a contact rule apply to every call of that number or wildcard, past calls included. Add or change them and the whole call log updates; clear the tag or delete the rule and each call goes back to its own classification (the one the AI gave it, or the one you chose by hand in the call log). Calls left directly to the phone (`📱 ON THE PHONE`) always keep their phone badge, even when a contact rule adds a custom tag or you choose a label by hand: both appear together (for example `📱 ON THE PHONE · 🟣 Family`). A Blacklist rule without a custom tag shows the blacklist label; calls it rejected go back to the general label when the rule is deleted. The note works as the caller name only when no name was heard during the call. A tag chosen by hand in the call log is replaced when a rule with a custom tag matches that number.
* **🎨 Custom Tag Icons:** Every custom tag of a contact rule has an icon (color) chosen from a dropdown next to the tag text, so tags are easy to tell apart in the call log. New tags start with 🟣, a color the standard labels do not use; change it at any time or choose *No icon*. The icons offered are listed under `contact_tag_icons` in the language file (`gui.json`), and the icon is stored as the first character of the tag, so no database change is needed.
* **🧭 Contacts & Wildcard Rules Layout:** Wildcards let one rule cover many numbers. * replaces any group of digits and ? replaces exactly one digit. Example: 626288* blocks or whitelists every number that starts with 626288. If several rules match, the exact number wins, then the most specific wildcard. If an exact rule has an empty tag and also matches a wildcard rule of the same type (`whitelist` or `blacklist`), it inherits the tag from the most specific matching wildcard without changing any other field of the exact rule. The web GUI shows the list of rules first, with the form to add a new rule below it.
* **👁️ Independent filters by categories and numbers:** above the *Call Log* and above the *Caller Messages* there are **two independent selectors** where you can choose **several categories and/or contacts or wildcard rules** at once. You can show one set of categories/numbers in *Call Log* and a different one in *Caller Messages*, and the *✖ Show everything* button clears only its own section. Both filters are saved in `switchboard.db` (`contact_filter_calls` and `contact_filter_messages`), so they persist across browser reloads, restarts and devices (including the Android app). If a category or contact rule is deleted, it is removed automatically from the saved filters. A number is counted under the rule that handles it (an exact number before a wildcard that also matches it) and a rule under the first category that fits its tag. *Mark all as read* only affects the messages shown while the *Caller Messages* filter is on.
* **📱 The phone's own anti-spam comes first:** contact rules are applied by the switchboard, after your phone has already done its own filtering. A whitelisted number that the phone blocks or screens automatically never reaches the switchboard, so the whitelist cannot override it; fix that in the phone's own settings (unblock the number, save it as a contact, or turn that phone option off). See [SPAM filter mode and your phone's own anti-spam](#phone-antispam).

<a id="spam-filter-mode"></a>
#### 🛡️ SPAM Filter Mode (every call stays on the phone except SPAM)

Switch it on in the Web GUI (settings column, *SPAM filter mode*). The switchboard then works as a SPAM filter only:

*   **Blacklist** rules reject the call, as always.
*   **Whitelist** numbers (contacts) stay on the phone: it rings and, when you answer, the sound stays on the phone.
*   **Unknown numbers** (not in your contact list, including hidden numbers) are your choice: *Leave them on the phone* (default) or *Let the AI answer them*.
*   **SPAM** is hung up and logged with the SPAM label.

The SPAM check starts when the call rings, so nothing is delayed: if the number turns out to be SPAM and you have not answered yet, the call is hung up and your phone stops ringing. If you already answered, the call is left alone and only logged as suspected SPAM. A number already checked in the last days is decided at once. If you chose that the AI answers unknown numbers, it answers only after the SPAM verdict (up to a few seconds more than the usual waiting time). If the text model has no requests left, numbers cannot be checked and they go through as unknown.

**What stops applying while the mode is on** (the Web GUI shows it and nothing is erased):
*   The per-contact options of the whitelist (instructions, greeting, memory and *Leave these calls to the phone*) are disabled: every whitelist number stays on the phone anyway.
*   *Automatically hang up confirmed SPAM* is disabled and always on.
*   If the AI answers nobody, the options of the AI are greyed out: wait before answering, call memory and categories, priority keywords, transcription, speaker monitoring, audio tuning, owner and identity. If the AI answers unknown numbers, they stay active.
*   Everything keeps its stored value. When you switch the mode off, every option works again exactly as you left it.
*   The **Pause** has priority: while the switchboard is paused, calls are handled as the pause says, without the SPAM filter.

<a id="phone-antispam"></a>
#### 📱 SPAM Filter Mode & Your Phone's Own Anti-Spam

**The switchboard is never the first filter.** A call goes through these layers, in this order, whatever the mode of the switchboard:

1. **Carrier / network:** some carriers already block or flag known spam before the call reaches your phone.
2. **Your phone's blocked numbers, anti-spam and call screening:** the ones of the OS/manufacturer or of a third-party app that your phone allows to filter calls (Truecaller, Hiya...). They run on the phone itself.
3. **Bluetooth link (HFP):** only what the phone decides to report arrives here: the incoming call notice and the number. The audio only comes to the switchboard if the switchboard answers.
4. **The switchboard:** contact rules (whitelist, blacklist, wildcards), SPAM lookup and, if enabled, SPAM filter mode.

Layers 1 and 2 act with SPAM filter mode **on or off**, and also when you choose *Leave them on the phone*. That option only decides *who handles the audio* of a call that got through; it does not switch off the phone's own filter. In the same way, the switchboard does not replace your phone's anti-spam: it adds a second opinion behind it, with AI processing, live SPAM databases and wildcard rules.

**What the phone makers document, and what they do not.**

*   **Android** lets the phone app or a call-screening app answer each new call from an unknown number by *blocking* it, *rejecting* it as if the user had done so manually, or *silencing* it. Users can choose to have spam calls silently rejected, and those calls are recorded in the phone's call log. A silenced call is still shown to the user, only without a ringtone ([Android Telecom documentation](https://developer.android.com/develop/connectivity/telecom)).
*   **iPhone** has *Blocked Contacts* (you receive no calls from them), *Silence Unknown Callers* (calls from numbers that are not in your contacts go to voicemail) and call screening such as *Ask Reason for Calling*, where the caller is asked why they call before your phone even rings ([Apple support](https://support.apple.com/111106)).
*   **Neither documents whether a call handled this way is also announced to a Bluetooth hands-free device.** The table below is what normally happens according to how these mechanisms work. It is an expectation, not a guarantee, and it can differ between manufacturers, OS versions, anti-spam apps and settings.

| What the phone does with the call | Does it normally reach the switchboard? | What you see |
|---|---|---|
| Nothing (no anti-spam active) | Yes | The switchboard is the only filter. |
| **Only labels** it (for example "suspected spam" on the screen) but lets it ring | Yes | The switchboard processes it with its own filters. The phone's label does not influence the switchboard's verdict. |
| **Silences** it (no ringtone; for example *Silence Unknown Callers* or a screening app's *silence* option) | Uncertain. On Android the call is still a normal incoming call, just without ringtone, so it probably arrives; on iPhone unknown numbers go to voicemail and may not arrive | If it arrives, the switchboard handles it as usual while the phone stays quiet. |
| **Blocks or rejects** it (blocked-numbers list, *block spam calls* options of the phone app or of a third-party anti-spam app) | **No.** Verified by the author with the blocked-numbers list of a recent Android phone (Motorola edge 50 fusion): absolutely nothing reaches the switchboard and the call goes to the carrier's voicemail. Other blocking options are expected to behave the same way but have not been tested | Not answered and not logged by the switchboard. Look for it in the phone's call history, spam or blocked list. |
| **Screens or answers** it with a phone assistant (Google Call Screen, *Ask Reason for Calling*, Live Voicemail and similar) or diverts it to voicemail | Most likely not: the phone has already taken the call | The switchboard does not take part in that call. |

**Anti-spam apps that look the number up online** may behave differently: they need a moment to get a verdict, so the call can already be ringing, and reaching the switchboard, before the app labels, silences or hangs it up. In that case the phone's app and the switchboard act at the same time, and the switchboard may already be answering. This is an expectation, not a tested result.

**Check it on your own phone (5 minutes).** Nothing here changes any setting of the switchboard.

1. On the machine that runs the switchboard, follow the live log: in the terminal where you launched `my_gui.sh` or, if you use the systemd service, with `journalctl --user -u ai-switchboard.service -f -n 100 -a -o cat`.
2. Call your phone from a second phone, one test per phone setting: number in the phone's blocked list; spam filter set to block; spam filter set to silence or to label only; unknown callers silenced.
3. After each call, check whether the log shows an incoming call and whether the call appears in the switchboard's call log. A call that appears in the phone's own history but not in the switchboard's was stopped by the phone before reaching Bluetooth.

**Practical consequences:**

*   **A call is missing from the switchboard log:** it is not necessarily a bug. If your phone blocked or screened it, the switchboard never knew about it. Check the phone's own call history and its blocked/spam list first. A call blocked on the phone normally goes to your carrier's voicemail (if enabled), not to the switchboard.
*   **You want the switchboard to evaluate every call** (whitelist exceptions, AI categories, custom tags, its own SPAM lookup): set the phone's anti-spam to *label only* and turn off its automatic blocking and screening. Otherwise the phone decides first and the switchboard only sees what is left.
*   **You prefer your phone's filter to act first:** leave it as it is. The switchboard works as a second layer behind it; a call can be stopped by either of the two without conflict.
*   **A whitelisted number is blocked by the phone:** the switchboard's whitelist cannot override a block made on the phone. Unblock the number or save it as a contact in the phone's own settings.
*   **A call hung up by the switchboard** (blacklist or confirmed SPAM) is rejected by the phone from its point of view, so the phone may also show it as a rejected or missed call in its own history.
*   **Privacy:** calls that the phone screens or answers by itself are processed by your phone's manufacturer or by the anti-spam app, under their own terms. That processing is outside this project; the switchboard only handles what the phone passes to it.

#### 🛡️ Optional CLI SPAM Test

You can also test any phone number against your configured SPAM providers from the terminal.
Run it from the project directory (also when connected via SSH):
```bash
cd ~/AI-Bluetooth-Phone-Assistant
source venv/bin/activate        # use your own environment name if different (.venv, conda...)
python3 phone_assistant.py --test-spam +34600000000
```

<a id="call-handling"></a>
### 📞 Call Handling: Handset Takeover, Goodbye & Transcription Modes

<a id="live-handset-takeover"></a>
#### Live Handset Takeover

**📱 Live Handset Takeover:** Pick up your phone or switch audio away from Bluetooth mid-call to pause the AI, and switch back to Bluetooth to resume. If the caller's audio stops without you touching the phone, the console says `Caller audio stream lost`: the switchboard cannot tell a real takeover from a Bluetooth audio link that dropped.

*Hold mode is explained in the [Audio Tuning Guide](#hold-mode), because how it behaves depends largely on the quality of the audio.*

#### Goodbye and hanging up
When Gemini says goodbye or calls its hang-up tool, the switchboard treats it as an **intention**, not as an order. It lets the farewell audio finish and watches what the caller does:
* The caller says a real goodbye, or stays silent for `farewell_grace_seconds` (2 s by default, or 0.5 s when the closing vote already confirmed the caller ended the conversation): the call is hung up.
* The caller answers with something that is not just politeness ("OK, thanks", "no, nothing else" are polite; a question or a new request is not; the polite words are listed in `farewell_ack_words` in `assistant.json`), the secretary starts a new turn, or her last sentence is a question: the hang-up is **cancelled**.
* A short text-model vote can also veto the hang-up for 20 seconds when the caller has clearly not finished.

When a hang-up is cancelled or ignored, the switchboard also **answers Gemini's hang-up tool call** ("the call was not hung up") and sends a short instruction (`hangup_cancelled` in `assistant.json`) so that the secretary keeps attending the caller instead of staying silent. If the secretary asks to hang up again during the 20 seconds after the text model said the caller has not closed the call, the request is ignored and only the tool call is answered, with the note `hangup_ignored_note` ("do not say goodbye again nor invoke hangup until the caller speaks"); no new text is sent, because a text restarts her turn, cuts her sentence and made her repeat the goodbye in a loop.

When the caller speaks over the goodbye of the secretary, the switchboard does not hang up on the silence of the transcription: the server reports the caller speaking, but the transcription arrives only when the sentence ends, so the hang-up waits up to `FAREWELL_CALLER_SPEECH_WAIT_SECONDS` (8 s) for it. A goodbye or an acknowledgement ("vale, gracias") hangs up at once; anything else ("espera, espera", a question) cancels the hang-up; if no transcription arrives (noise without voice) the hang-up goes on after that time. The `caller_closing` vote of the text model also answers *no* when the goodbye is only an example or part of a test. If the caller's closing words are not recognized as polite, the safe side is a call that stays open until the inactivity timer ends it.

<details>
<summary>🧪 <b>Advanced:</b> what the optional transcription modes (Whisper.cpp / Gemini) change</summary>

&nbsp;

None of them changes the live decisions. The switchboard's rules for hold, return from hold, goodbye detection and priority keywords always read Gemini's **live** transcription, because they have to react while the caller is still talking (and the AI itself listens to the audio, not to any transcript). The Whisper text arrives later, so it cannot take part in those decisions. The only small exception is a safety rule: when the AI tries to hang up during a hold, the switchboard looks for a goodbye word in the last part of the transcript, and in real-time mode that part can already include Whisper's version.
* **Real-time (Whisper.cpp):** after each caller turn, Whisper transcribes that turn and its text is added next to Gemini's in the transcript (`Gemini text | [Whisper]: …`). The analysis made at the end of the call (tag, spam score, summary, caller name) reads this transcript with both versions. In this mode Whisper only receives the audio that passed the noise gate and the echo suppression, so it cannot recover what was muted.
* **Online (`gemini-3.5-transcribe-live`):** the caller's speech is sent to Google while the call goes on and its text is shown next to Gemini's own. It only receives the speech that passed the noise gate and the echo suppression, and it does not need any local processing, so it is the option for small boards where Whisper.cpp is too heavy.
* **Whisper.cpp at end of call** and **Gemini at end of call:** once the call is over, the whole recording of the caller (which is not affected by the gate or the echo suppression) is transcribed again and compared with the live text. The saved transcript keeps every line of the live one (the assistant, the system and the filtered lines, with their times) and each caller line where the new text is different gets that text after it, in grey, with the name of the engine. If the engine returns something unusable, the live transcript is kept as it was. The tag, spam score and summary were already decided before this step from the live transcript and are not recalculated.

</details>

<a id="audio-tuning-guide"></a>
### 👋 Greeting Styles, Long Calls & Calls Left to the Phone

*   **Greeting style:** in the settings column choose how the initial greeting is said. *Exact* says your text word for word and asks who is calling more firmly (up to two times): it is the best choice for a legal notice such as "this call is being recorded". *Adaptive* sounds like a person: the assistant greets in its own words, tries to give the essential points of your greeting (any notice too) once, and asks who is calling at most once, without insisting. If the caller speaks first or over it, it answers them first and fits the points in later. It will not be perfect every time: if a notice must be said on every call, use *Exact*. In *Adaptive* the option *Protect the initial greeting* does not apply; only the first second and a half after answering is ignored (the clicks and noise of picking up).
*   **Offering to take a message:** the assistant offers to take a message once per call. If the caller says no, she does not offer it again, not even if the caller changes the subject, unless the caller asks to leave one. It is a rule in the instructions of each language (`assistant.json`), so you can adapt it. As with any instruction given to an AI, it reduces the repetition but cannot be guaranteed in every call.
*   **Saving only real messages:** the `save_message` rule of the instructions (`assistant.json`) says that only a clear message, notice or appointment is saved: isolated fragments, loose numbers or what sounds like background noise (television, other people) are not saved, and if it is unclear she asks what the caller wants to pass on. As with any instruction given to an AI, it cannot be guaranteed in every call.
*   **Greeting style per whitelist number:** every *whitelist* rule (a number or a wildcard such as `626288*`) has its own *Greeting style for this number*: *Use the general setting* (default), *Adaptive* or *Exact*. What you choose there replaces the general style for those numbers only.
*   **One greeting per number, per category or for everyone:** the *Initial greeting* is the general one. Each contact rule has its own *Greeting for this number* and each category its own *Greeting for this category*. The call uses the first one that is filled in: number, then category, then general. Leave them empty to use the next level. The greeting *style* (adaptive or exact) follows the same idea: the whitelist rule first, then the category, then the general setting; each category has a *Greeting style for this category* selector, whose default is *Use the general setting*. Since the greeting is said before the caller speaks, the category here is the one already known for the number (its tag, or the category of its last call), never one detected from the keywords of the current call; unknown callers get the general style.
*   **Long calls:** Google cuts the connection with the AI after about 10 minutes, and the audio session after 15. With *Long calls* switched on (default) the switchboard opens a new connection by itself and the call goes on. With it switched off, the call is cut when Google closes the connection. In a very long call the assistant may forget something said at the very beginning.
*   **Maximum length of a call:** whatever you choose, no call lasts more than 30 minutes. When the time is up, the assistant tells the caller politely that the call has to end and hangs up (after 20 seconds at most, even if the caller keeps talking). This limit covers the waiting time and the category settings too. Time on hold is also limited to 15 minutes in total. Both limits are constants at the top of `phone_assistant.py` (`CALL_MAX_TOTAL_SECONDS` and `HOLD_MAX_TOTAL_SECONDS`).
*   **Leave calls to the phone:** tick *Leave these calls to the phone* in a *whitelist* contact rule and the switchboard will not answer that number: it rings on your phone and, when you answer, the sound stays on the phone instead of going through Bluetooth to the switchboard. In the *Pause* section, *While paused, leave the calls to the phone with their own audio* does the same for every call: while paused with that option, the phone is disconnected from the switchboard (no delay when you answer) and it is connected again when you resume. These calls appear in the call log as *On the phone* (the paused ones are not logged). This depends on the phone: if the sound still reaches the switchboard with yours, the switchboard cannot prevent it. The phone's own anti-spam still acts first on these calls too (see [SPAM filter mode and your phone's own anti-spam](#phone-antispam)).
*   **How a call left to the phone is followed:** the switchboard stays connected to the phone, so it sees the call ring and knows when it ends. About a second after you answer, it releases the call audio so the sound stays on the phone. From the moment the call rings until a second or two after that, the speakers of the switchboard are silenced, so the call is not heard through them. If you had muted the speakers yourself, nothing changes. While a call is left to the phone, the switchboard does not handle other calls (the phone answers them normally).

### 🛠️ Web GUI Maintenance: Daemon, SPAM Check & Linux Update

*   **Stop and start the daemon:** *Stop Daemon* stops the switchboard (the panel stays open) and *Start Daemon* starts it again from the panel. When it stops, the switchboard releases the Bluetooth link of the phone so the phone uses its own speaker and microphone again; when it starts, it connects the phone again by itself. If your installation does not allow starting it from the panel, *Stop Daemon* first shows a clear warning that it will not be possible to start it again from there.
*   **Lists and status panels that refresh on their own:** *Call Log*, *Caller Messages* and *Contacts* run as independent sections: local actions (filters, paging, editing/deleting phrases, changing a call tag or caller name, deleting audio or call records, marking messages read/unread or deleting them) reload only that section instead of the whole page. Actions that affect another column (*Whitelist*, *Blacklist*, *Check SPAM*, updating/deleting contacts, or saving categories) refresh the full page so everything stays in sync. Status panels auto-refresh in the background without reloading the page: the switchboard status badge and the Bluetooth connection/phone battery panel refresh every 15 s, Tor refreshes every 5 s while starting/stopping and every 15 s when steady, and the Bluetooth pairing panel refreshes every 5 s while a command is running and every 30 s when idle.
*   **Choose what you see and in which order:** the folded block *👁️ Visible sections*, at the top of the page, lists the sections of each column with a box and the arrows ▲ ▼. A section you untick is not built at all, so the page loads faster (the saving is noticeable on a phone); its settings are kept and keep working. *Show all sections* brings everything back. The arrows move a section up or down **inside its own column** (it does not jump to another column): the order is saved at once in the database and kept after restarting. On a phone, where the columns are shown one below the other, the order is column 1, then 2, then 3. *Restore the original order* goes back to the default arrangement. The default order of the third column is: Identity, Owner, Wait before answering, PC speaker monitoring, Audio/Echo/VAD tuning, Switchboard & Linux server control, Phone Bluetooth connection, Remote access (Tor), Linux system update, Network SPAM protection, SPAM filter mode, Data Cleanup, Models in use, Transcription mode, Priority keywords and Call memory & category rules.
*   **Check SPAM of a call:** every call of the log has a *Check SPAM* button. It copies the number into the *Test Phone Number Against SPAM Providers* box (settings column) and opens it, so you only press *Run SPAM Test*.
*   **Data cleanup (manual and automatic):** the *Data Cleanup* section has two numbers (days of audio and days of call records to keep, saved in the database) and three buttons that delete right now. The tick *Clean up automatically once a day* (off by default) makes the switchboard do the same by itself when it starts and then every 24 hours, never during a call, and writes a `[Cleanup]` line with the totals. Messages are matched by their own date, not only by their call. The automatic cleanup never deletes unread messages; the *Delete Records* button deletes the old ones, read or not.
*   **Update Linux:** the *Linux system update* panel runs `apt update` and `apt upgrade`, asks for the sudo password, and shows the progress live. At the end it says if everything went well or lists the lines with errors, and tells you if a reboot is needed. It refuses to start while a call is in progress. Do not turn the server off while it runs.
*   **Care of the SD card / eMMC:** the switchboard writes to disk as little as possible. The "I am alive" signals are kept in memory, the live transcript is saved every couple of seconds, and the messages and the final data of each call are saved safely. If the power fails, the database does not get corrupted; at most the last live transcript update is lost.

### 🔊 Audio, Echo & Voice Detection Tuning Guide

> ✅ **You probably do not need this section.** The default values work well in most cases, so if your calls sound and transcribe fine, leave everything as it is. Come here only if you notice a specific problem (she answers too slowly, interrupts the caller, misses quiet voices, reacts to noise…). The parts marked **🧪 Advanced** are for the curious and for experienced users; you can skip them.

The secretary can only react to what she hears. The **Audio, Echo & VAD Tuning** block of the Web GUI controls how the caller's voice is cleaned, how loud it is and how the system decides when the caller starts and stops talking (*VAD* = Voice Activity Detection, the part of Gemini Live that notices when somebody is speaking). That affects:

* **How fast she answers:** how long she waits before deciding that the caller has finished.
* **Interruptions:** whether noise makes her stop or answer for nothing, and whether she misses a quiet caller.
* **Hold mode and transcript quality:** the switchboard decides hold, goodbye detection and priority keywords from the words it recognizes, and the AI itself reacts to what it hears, so poor audio can mean a missed hold, a false wake-up or an answer at the wrong moment.

Changes apply from the **next call**. Change **one setting at a time**, in small steps, and test with a real call. The table shows the default values, so you can always go back.

#### The settings

| Setting (Web GUI label) | Default | Range | In one sentence |
| :--- | :--- | :--- | :--- |
| **Enable Software Echo Suppression (Half-Duplex)** | Off | On / Off | Mutes the caller's audio while the secretary is speaking. |
| **Protect Initial Greeting from Early Line Interruptions** | On | On / Off | Mutes the caller's audio while the greeting is played. |
| **Caller Mic Gain (x)** | 1.5 | 0.5 – 5.0 | The volume of the caller's voice. |
| **Base Noise Gate (RMS)** | 55 | 0 – 100 | Sounds quieter than this are treated as silence. |
| **VAD Start Sensitivity** | HIGH | HIGH / LOW | How easily she decides that the caller started speaking. |
| **VAD Prefix Padding (ms)** | 250 | 50 – 1000 | How much speech she must hear before accepting that the caller started speaking. |
| **VAD End Sensitivity** | HIGH | HIGH / LOW | How easily she decides that the caller stopped speaking. |
| **VAD Silence Duration (ms)** | 750 | 200 – 2000 (steps of 50) | How long a silence must last before she decides that the caller finished. |
| **Hybrid VAD** | on | on / off | The switchboard itself tells Gemini Live when the caller stopped speaking (see *Hybrid VAD* below). |
| **Hybrid VAD · Silence that ends the speech (ms)** | 850 | from *VAD Silence Duration* to 1500 (steps of 50) | How long the switchboard must hear silence before it signals the end of the caller's speech. It is *VAD Silence Duration* plus 100 ms, and every time you change *VAD Silence Duration* it becomes that value plus 100 ms again (you can then adjust it). It can never be lower than *VAD Silence Duration*. |
| **Hybrid VAD · Noise level counted as silence** | 0.35 | 0.1 – 0.8 (steps of 0.05) | A sound quieter than this fraction of the recent voice level counts as silence, so a steady noise such as a TV does not keep the turn open. |
| **Open the Bluetooth voice link while the AI connects** | on | on / off | The player starts as soon as the conversation connects, with a silence in front, instead of waiting for the first sentence: the voice link that has just been opened swallows the first audio. |
| **Silence before the first audio of a call (ms)** | 700 | 0 – 2000 (steps of 50) | The silence played at the start of the first audio of every call (restarts of the player in the middle of a call use only 120 ms). It also covers a call that comes after another one whose audio stayed on the phone (for example with SPAM filter mode on). |

#### Quick troubleshooting

| What you notice | What to try (one change at a time) |
| :--- | :--- |
| The first words of the secretary do not reach the caller | Raise *Silence before the first audio of a call* by 200–300 ms (up to 2000) and keep *Open the Bluetooth voice link while the AI connects* on. The delay of the greeting hardly grows, because that silence plays while the AI connects. |
| She answers too slowly | Lower *VAD Silence Duration* by 50–100 ms; keep *End Sensitivity* HIGH. |
| She waits a long time to answer when a TV or other steady noise is on | Keep *Hybrid VAD* on. If it still waits, raise *Noise level counted as silence* to 0.45–0.5. If it cuts the end of the caller's words, lower it or raise *Silence that ends the speech*. |
| She answers while the caller is still thinking or dictating numbers | Raise *VAD Silence Duration* to 1100–1500 ms and set *End Sensitivity* to LOW. |
| She misses quiet callers or their first words | Raise *Caller Mic Gain* by 0.5 or lower the *Base Noise Gate* by 5; keep *Start Sensitivity* on HIGH (default) or try a lower *Prefix Padding*. |
| She reacts to the hiss of the line or to clicks; nonsense or `[Noise Filtered]` in the transcript | Raise the *Base Noise Gate* by 5; try *Start Sensitivity* LOW (HIGH is the default) and keep *Prefix Padding* at its default (250) or higher; lower the gain if the voice sounds distorted. For a TV or voices behind the caller see [below](#tv-or-voices-behind-the-caller). |
| She hears her own voice and repeats or interrupts herself | Turn on *Software Echo Suppression*. |
| She asks "are you there?" while the caller speaks softly | The gate may be too high or the gain too low (or echo suppression is muting the caller); adjust them in that order. |
| The greeting is cut when the call is answered | Keep *Protect Initial Greeting* on. |
| The first words of a caller who speaks at once are lost | Turn *Protect Initial Greeting* off. |
| Hold is not activated when the caller says "one moment" | Improve the audio (gain, gate) or lower *Prefix Padding* so a short phrase is not lost. The switchboard registers the hold only when it recognizes the phrase; the AI may still stay quiet or answer on its own. |
| Hold ends by itself, or she reacts late when the caller returns, with a TV or voices behind the caller | See [TV or voices behind the caller](#tv-or-voices-behind-the-caller). |

Every setting is a compromise (fast vs. patient, sensitive vs. noise-proof), and what works best depends on your phone and on your usual callers.

#### What each setting does

**Software Echo Suppression (Half-Duplex).** While the secretary is speaking, whatever comes from the caller's line is replaced by silence before Gemini hears it. **Turn it on** if she hears her own voice coming back (echo from a speakerphone, a car kit or a poor line) and gets confused, repeats herself or interrupts herself. **Leave it off** otherwise: with it on, the caller **cannot interrupt** her while she talks, and what the caller says in that moment is not heard or transcribed (the call recording still keeps it).

**Protect Initial Greeting.** While the greeting plays (at most about 8 seconds) the caller's audio is muted, so clicks, line noise or a quick "hello?" when the call is answered do not cut the greeting. **Keep it on** for a clean, complete greeting. **Turn it off** if you prefer that she can be interrupted from the very first second; the price is that noise at pick-up can cut the greeting.

**Caller Mic Gain.** The volume of the caller's voice before Gemini hears it; it also changes the volume of the call recording. **Too low:** quiet callers are missed and transcripts get worse. **Too high:** loud parts distort and background noise is amplified, which causes false detections and garbled text. Change it in steps of 0.5. Many phones already boost the voice automatically, so avoid a high gain on top of that.

**Base Noise Gate.** Anything quieter than the gate is replaced by silence before Gemini hears it. It **adapts by itself** to the noise of the line and is a bit higher while a call is on hold. It works on a very low volume scale, so it removes **the hiss of the line and very quiet noise**; a TV playing at normal volume next to the caller is usually well above it and **cannot be filtered out with this setting**. **Lower it** (steps of 5) if quiet callers are cut or words are missing at the start or end. **Raise it** if hiss, hum or distant voices reach Gemini and you see nonsense or `[Noise Filtered]` in the transcript. The gate only affects what Gemini hears: the call recording keeps the full caller audio.

**VAD Start Sensitivity.** **HIGH (default):** quieter and shorter sounds count as speech: she reacts faster and is less likely to stay waiting without answering when the caller gives short or hesitant sentences, but noise can interrupt her and she may sometimes answer before the caller has finished (see *She answers while the caller is still thinking* in the table above). **LOW:** she needs clearer speech to decide that somebody started talking: fewer false triggers from clicks, coughs or noise, so she is interrupted less, but a soft-spoken caller may be noticed late and some sentences may go unanswered.

**VAD Prefix Padding.** Despite its name, this is the **minimum amount of speech she must hear before accepting that the caller started talking** (it is not a recording buffer). **Lower values** (50–200 ms): very short words such as "yes", "no" or "hello" are noticed, but short noises also count. **Higher values** (500 ms or more): short noises are ignored, but a very short word may be missed.

**Hybrid VAD.** Its silence is never lower than *VAD Silence Duration*: in tests, a hybrid silence below the 750 ms of the server cut sentences at the pauses of the caller, so the hybrid VAD must never decide the end of the speech earlier than the server would; it only gains time when a noise keeps the server waiting. The Gemini Live server normally decides by itself that the caller finished, after it finds a silence of *VAD Silence Duration*. With a loud TV or other steady noise that silence may never come, and the secretary stays quiet. With the *hybrid VAD* the server keeps detecting where the caller **starts**, and the switchboard tells it (`audio_stream_end`) when the caller **stopped**. The switchboard decides it when, after real speech (at least 250 ms), it hears *Silence that ends the speech* with nothing above the noise gate **or** above *Noise level counted as silence* times the recent voice level. Short noises never signal anything, and if this detector does not trigger, the server detection works as a fallback. Google warns that a client detector that is too aggressive can cut speech: if that happens, lower the fraction or raise the silence, or turn the option off. It cannot separate a voice from a noise that is as loud as the voice: for that, raise the *Base Noise Gate* or reduce the volume of the TV.

**VAD End Sensitivity and VAD Silence Duration.** These two work together and are the main controls of the **answer speed**. *End Sensitivity* says how readily a pause counts as the end of the sentence, and *Silence Duration* says how long that pause must last.
* **Faster answers:** End Sensitivity HIGH and a short silence (400–600 ms). Risk: she answers while the caller is only taking a breath or thinking, and cuts into names, phone numbers or spelled words.
* **More patient:** End Sensitivity LOW and a long silence (1000–2000 ms). Better for slow speakers, older callers and for leaving messages, but answers feel slower.

<details>
<summary>🧪 <b>Advanced:</b> exact behavior of the noise gate</summary>

&nbsp;

The gate looks at the original loudness of the caller's audio, **before** the gain is applied, so the gain does not change what the gate lets through. The switchboard keeps measuring the background noise of the line and raises the gate when the line is noisy (up to about 65), but never below the base value you set; if you set the base above 65, your value is used as it is. While a call is on hold the gate is raised by 15 more (up to 80). Even 80 is about 52 dB below the maximum level, which is why it cannot remove a TV. At the start of each call the terminal prints the gain and the base gate in use (`[Mic] Active on node … (Gain: …, Base Gate: …)`).

</details>

<a id="noise-warning"></a>
#### Noise or echo warning
Off by default. When it is on, the secretary tells the caller **once per call** that the sound reaches her poorly, using the sentence `noise_warning_phrase` of each language's `assistant.json` (by default: *the sound is reaching me poorly, if you can, improve your voice or the conditions of the call*). She says it in the language the caller is using, and the transcript shows a system line when it happens.

How it decides: every time the caller **interrupts** the secretary, the switchboard waits a few seconds for real caller speech (a line of at least a few words). Interruptions that no speech confirms count as *noise events*. When enough of them happen in a short time, the warning is given when the secretary finishes her next turn. It never filters or removes any line of the caller, and it does not warn during hold or while the call is ending. It does not measure the quality of the voice in general (that would cause false alarms): it only reacts to the line being cut again and again without anybody being heard, which is what the noise or the echo of a hands-free car kit produces.

| Setting (Web GUI label) | Default | Range | In one sentence |
| :--- | :--- | :--- | :--- |
| **Warn the caller when the line has noise or echo** | Off | On / Off | Turns the warning on. |
| **Interruptions without speech needed to warn** | 4 | 2 – 10 | How many interruptions with nobody heard are needed. |
| **Time window (seconds)** | 60 | 20 – 300 | They must happen within this time. |
| **Seconds to wait for speech after an interruption** | 10 | 3 – 30 | If words are heard within this time, the interruption does not count. Callers who speak at length need more time, because their words arrive when they finish. |
| **Words that count as caller speech** | 3 | 1 – 8 | A shorter line (such as one word of noise) does not confirm an interruption. |

These values are a starting point: tune them with real calls. Lower numbers warn sooner and may warn in a call with a few short interjections ("yes", "ok"); higher numbers warn later or never. With **VAD Start Sensitivity** on HIGH (default) short words of the caller are heard more often, so more interruptions are counted and noise interrupts her more; LOW counts fewer.

#### Strange words said by the secretary
Sometimes the model answers an instruction of the switchboard (for example the reminder of the greeting, which ends with "if you already said it, produce no audio") with a marker such as `<no speech>` or `{pause}` instead of staying silent, and it may be heard as strange words. The switchboard already removes those markers from the transcript. It also (1) does not send that reminder when the secretary has already said the greeting again by herself after being cut by line noise, and (2) drops the audio of a turn whose whole text is a marker or an empty placeholder, as long as nothing else was still playing. What has already been played cannot be taken back, and a noise without any text cannot be detected.

#### Hold mode
Hold is handled by **two parts that work at the same time and do not always agree**:
* **The switchboard's own rules.** It puts the call on hold when the **caller clearly asks to wait** ("one moment", "hold on", "don't hang up"…). The secretary's own acceptance phrase ("I'll wait") counts only if the caller asked to wait in the last 25 seconds. In every other case a short **text-model vote** decides, and merely mentioning, testing or proposing the hold function ("we can also test the wait") counts as *no*. The call leaves hold when it recognizes a return phrase or the assistant's or owner's name, after two real answers from the secretary, by a vote, or when the Whisper / online transcription shows the caller is back. While on hold it uses a stricter noise gate and a wait limit (15 minutes in total at most).
* **The AI itself.** Gemini keeps listening all the time and decides on its own whether and when to speak, following its instructions and what it hears. The switchboard does not mute it or give it an order when hold starts or ends (the only exception is a reminder of the time limit when the secretary herself accepts a short hold). So the AI can start talking before the switchboard has noticed the return, stay silent after it has, or react to a TV or to someone near the caller.

This is why hold can sometimes seem late, early or inconsistent, and why no setting can make it fully predictable. What helps is to give both parts the cleanest possible audio:
* If noise garbles "one moment", the switchboard **does not register the hold**, and she may keep talking or ask if the caller is still there.
* Background voices (a TV, for example) are heard by the AI too: they can make her **react late** or **speak by herself**, and if their words happen to contain a return phrase they can **wake her up**.
* If the gate is too high or the gain too low, the caller who comes back with a soft voice is **not heard**; she keeps waiting, and the wait limit may end the call.

#### TV or voices behind the caller
This is the hardest case, because the secretary cannot tell a TV from a person.
* The **Base Noise Gate does not help much here**: it removes the hiss of the line, not a TV at normal volume.
* She hears the TV as speech. While it keeps talking there is **no silence**, so she needs longer to decide that the caller finished, and the transcript mixes the TV with the caller's words. The AI may also answer the TV on its own. That is why the reaction after a hold can be late or odd, and the transcription poor.

What can help:
1. **The caller's side** makes the biggest difference: a lower TV volume, moving to another room, or a phone with noise suppression / voice isolation for calls.
2. **Do not raise *VAD Prefix Padding*** for this problem: return phrases are short ("hello?") and a high value can make her miss them.
3. **For faster reactions whenever there are pauses:** *End Sensitivity* HIGH and a *Silence Duration* of 500–700 ms (the default 750 ms is a balance that avoids cutting most mid-sentence pauses). If the TV never stops, this cannot help.

<details>
<summary>🧪 <b>Advanced:</b> adding return phrases (for the curious and experienced users)</summary>

&nbsp;

During hold, the switchboard ignores text that does not contain a return phrase (the terminal log shows `Active Hold Ignored background noise / TV`). So the switchboard's own detection of the return depends on a **return phrase being correctly transcribed** among the noise. Keep in mind that this only affects the switchboard's rules: the AI hears the audio directly and may react on its own. In the `assistant.json` file of your language (`languages/<language>/assistant.json`), inside the `"words"` block, the `"return_triggers"` list holds those phrases (the assistant's name and the owner's name also count).

The matching is **exact**: single words must match as whole words and longer phrases as text, with no fuzzy or phonetic matching. You can add the **short phrases your callers really say**, written **the way the transcription writes them**; the `Active Hold Ignored background noise / TV '…'` lines of the terminal log (`./my_gui.sh --logs`) show what was heard when the caller came back. Make a backup of the file first, only add entries to the list and keep the keys unchanged. It applies from the next call.

</details>

#### What else changes the result (not adjustable here)
* **The caller's surroundings:** street, car, wind, a TV or several people talking, speakerphone use.
* **The mobile network and the line:** weak coverage and heavy compression produce distorted or missing syllables.
* **The phones, on both ends:** many phones apply automatic gain control, noise reduction with several microphones, or AI voice isolation.
* **The Bluetooth link:** distance and interference.
* **Language and accent:** accuracy changes with the language, the accent and uncommon names.

No setting can restore what never arrived: a call from a quiet place with good signal is transcribed far better than any setting can achieve.

<a id="debug-traces"></a>
### 🛠️ Debug Traces


> 🛠️ **Debug traces (advanced users and support only).** They are disabled by default. If you are asked to provide them, start the daemon with `python3 phone_assistant.py --debug` (or set the `SWITCHBOARD_DEBUG=1` environment variable). Each call then creates files in `debug/` (`.jsonl` and, if the audio player reports errors, `_pw-play.log`) containing call content and phone numbers. **These files contain sensitive information, so do not publish or share them without first reviewing and sanitizing their contents.** They are not deleted automatically; remove them with `rm debug/*` when they are no longer needed.

> ⚙️ **Enabling debug mode when using systemd:** If you run the application as a systemd user service (for example, `ai-switchboard.service`), adding `export SWITCHBOARD_DEBUG=1` to `~/.bashrc` will not normally work. Systemd services do not automatically load your interactive shell configuration files. Instead, add the following lines to the service's drop-in configuration file (`override.conf`), inside the `[Service]` section:
>
> ```ini
> [Service]
> Environment="SWITCHBOARD_DEBUG=1"
> ```
>
> If the section already exists, simply add the `Environment` line under it rather than creating a duplicate section. The variable will then be inherited by the startup script (e.g. `my_gui.sh --lan`) and passed to `phone_assistant.py`, provided the script does not explicitly remove or override it.
>
> **To apply the changes:**
>
> 1. Save and close the editor (in nano, press `Ctrl + O`, `Enter`, then `Ctrl + X`).
> 2. Reload systemd and restart the service:
>
>    ```bash
>    systemctl --user daemon-reload
>    systemctl --user restart ai-switchboard.service
>    ```
>
> 3. Verify that the variable has been applied:
>
>    ```bash
>    systemctl --user show ai-switchboard.service -p Environment
>    ```
>
>    The output should include `SWITCHBOARD_DEBUG=1`, for example:
>
>    ```text
>    Environment=PYTHONUNBUFFERED=1 SWITCHBOARD_DEBUG=1
>    ```
>
>    If the variable is missing, check that you edited the correct service drop-in file and that the `[Service]` section is correctly formatted.



---

<a id="directory-structure"></a>
## 📂 11. Project Directory Structure

```text
/AI-Bluetooth-Phone-Assistant
├── phone_assistant.py          # Main daemon (handles HFP, D-Bus, and Gemini Live)
├── my_gui.sh                   # Main GUI Launcher Script (Desktop and Headless/LAN aware)
├── gui.py                      # Web Control Panel (Streamlit GUI interface)
├── defaults.json               # Initial values of the settings (shared by the daemon and the Web GUI), the list of Gemini Live voices and the Google models used, with their reference limits and prices
├── install_system_deps.sh      # Automated system & Python dependency installer (--with-whisper optional)
├── switchboard.db              # SQLite Database (Auto-generated & migrated on launch)
├── requirements.txt            # Python package dependencies
├── /logs                       # daemon.log (headless mode, rotated at 5 MB) — auto-created
├── /debug                      # Debug traces (.jsonl and .log per call), only if debug is turned on; contain call content — auto-created
├── /onion_data                 # Private Tor instance & onion service keys (Remote Access) — auto-created
├── /android                    # Android app: full Gradle project, ANDROID_BUILD.md and the ready-to-install AI-Switchboard.apk
│
├── /models                     # Whisper.cpp Model Folder (Optional)
│   ├── ggml-medium.bin         # Multilingual model (for PC setups)
│   └── ggml-base.bin           # Lightweight model (for low-RAM PC setups)
│
├── /languages                  # Localization JSON files
│   ├── /en-US                  # English Default Locale
│   │   ├── assistant.json      # Core AI prompts, hold rules, and logic variables
│   │   ├── gui.json            # Web Control Panel translations & defaults
│   │   └── spam.json           # Default SPAM lookup URL templates + home numbering plan (country code and national number length)
│   │
│   ├── /es-ES                  # Spanish Default Locale
│   │   ├── assistant.json
│   │   ├── gui.json
│   │   └── spam.json
│
├── /recordings                 # Call audio logs directory (Auto-created)
│   ├── call_1234_client.mp3    # Isolated caller audio (32 kbps; WAV if lameenc is missing)
│   └── call_1234.mp3           # Mixed synchronized call recording (64 kbps stereo: Left=Caller, Right=AI)
```


---

<a id="architecture"></a>
## 🏗️ 12. Architecture & Design Philosophy

This application is built as a **Monolithic State Machine** functioning as a deterministic Telephony Middleware around the LLM:

1. **Active Silence & Hold Tracking:** Tracks seconds of inactivity (`time_without_user`) to prompt silent callers or execute grace-period disconnections, while extending timeouts dynamically when a call is placed on hold (`self.on_hold`) or matches priority keywords.
2. **Deterministic Guardrails (`CallPolicyEngine`):** Intercepts AI tool calls (`hangup`, `save_message`) and validates them against the real-time state machine to prevent premature disconnections during active holds and store structured messages in the inbox.
3. **Streaming Chunk Reconstruction & Echo Stripping:** Accumulates fragmented streaming text chunks in a 2.5-second sliding window (`_asst_chunk_buffer`) to reliably evaluate goodbye and hold triggers while stripping assistant phrase bleed from incoming transcriptions.
4. **Hardware Actuation & Post-Call Curation:** Translates AI intent into `oFono` D-Bus calls, isolates PipeWire audio channels, records synchronized stereo call recordings (MP3, or WAV as fallback), and generates concise AI call summaries for optional future context.

> 🔮 **Looking ahead: Local Speech-to-Speech Models**
>
> Future support for local speech-to-speech models could reduce or even eliminate the need for cloud-based AI services for live conversations. However, there are significant differences between available models in terms of conversational intelligence, contextual understanding, instruction following and, particularly, the reliability of tool calling. Being able to listen and speak in real time does not necessarily mean a model can reliably manage a complex conversation or invoke external functions correctly.
>
> Depending on the model, additional code or components may be needed to support external tools (function calling) and application-specific operations such as telephone call management. These tools could include functions to hang up, save a caller's message, wait for the caller to finish speaking, resume a conversation or transfer a call.
>
> When native tool calling is supported, the model itself decides when a particular tool should be invoked based on the context and meaning of the ongoing conversation, rather than simply matching keywords or analysing only the caller's latest short utterance in isolation. For example, it should understand when a caller has finished dictating a message and it is appropriate to save it, taking into account the information exchanged over several previous turns. The same applies to deciding when a conversation has genuinely reached a point where ending the call makes sense. The application then executes the requested function and returns the result to the model. Importantly, native tool calling does not guarantee error-free decisions: the existing middleware and its deterministic guardrails would remain responsible for validating these requests and controlling the actual telephony operations.
>
> Some newer speech-to-speech models already support native tool calling, but their reliability and contextual capabilities are not necessarily comparable to those of established commercial services. For example, NVIDIA's open NemotronLabs VoiceChat 11B supports native tool calling, but published benchmarks show weaker argument accuracy and overall tool-use success than Gemini Live. NVIDIA also documents limitations in retaining conversational context beyond its two-minute training audio window. Other open-source models, such as Moshi and PersonaPlex, provide real-time conversational speech capabilities but do not natively support tool calling. These limitations can make them less suitable for complex, multi-turn telephone interactions without additional components and development work.
>
> An alternative is to combine a local speech-to-speech model with a separate LLM capable of function calling, or use a conventional pipeline combining speech-to-text (STT), an LLM and text-to-speech (TTS). This could include a separate transcription component such as the already optionally implemented Whisper.cpp, alongside a local LLM to handle assistant tools and call-management operations. Several existing open-source projects already use variations of this combined approach. However, combining multiple models also introduces additional complexity, hardware requirements and potential latency.
>
> **For SBC-based deployments, a cloud-based model such as Google Gemini Live currently offers a particularly attractive balance of capabilities and hardware requirements.** The computationally intensive speech processing and language-model inference take place on Google's servers, leaving the local SBC responsible for telephony, audio handling and application logic. Its low-latency, bidirectional streaming API, session-level conversational memory, multilingual capabilities and native function calling make it particularly well suited to this architecture. With a reasonably fast and stable Internet connection, it can provide responsive, natural voice conversations without requiring powerful local hardware. Although other commercial models may outperform it in particular benchmarks, Gemini Live remains a very practical choice when balancing conversational capabilities, responsiveness, language support and the limited computing resources of conventional SBCs.
>
> Running comparable models locally with acceptable performance would generally require considerably more computing power, particularly when multiple models need to run simultaneously. This is well beyond the capabilities of conventional SBCs, even the most powerful mainstream boards. Specialized high-end edge-AI platforms are a different category, offering substantially greater computing capabilities, but they should not be confused with the hardware found in typical SBCs.

---

<a id="license"></a>
## 📝 13. License
This project (switchboard and Android app) is licensed under the **GNU General Public License v3.0 or later**. See the `LICENSE` file for details.

The Android app also contains third-party components under their own licenses (all compatible with the GPL v3): Tor (`tor-android`, `jtorctl`; BSD 3-Clause), AndroidX / Kotlin / Kotlinx Coroutines (Apache 2.0) and the Noto Emoji artwork of the icon (Apache 2.0, © Google). Their notices are shown inside the app under *About → Licenses*. The optional QR scan relies on the Google Play services code scanner, which is not part of this repository.
