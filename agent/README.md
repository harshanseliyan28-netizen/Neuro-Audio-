# NeuroAgent — Windows Local Extraction Agent

NeuroAgent connects your Windows PC to your Clerk-authenticated **Neuro Audio** account over an encrypted outbound `WSS` connection, executing `yt-dlp` and `FFmpeg` locally on your own network.

- No open inbound ports or public HTTP listener.
- Device credentials are stored in **Windows Credential Manager** (`NeuroAudioAgent`).
- Remote job URLs are validated locally against SSRF rules.

---

## Setup & Pairing

1. Ensure **FFmpeg** and **FFprobe** are installed (e.g. `winget install Gyan.FFmpeg`).
2. Either run `dist\NeuroAgent.exe` (built via `build.bat`) or run from source:
   ```powershell
   cd agent
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. In the Neuro Audio web app, sign in with Clerk, open **Local Agent**, and generate a one-time pairing code.
4. Pair this PC:
   ```powershell
   python -m neuro_agent.cli pair --server https://neuro-audio.onrender.com --code XXXX-XXXX --name "My Windows PC"
   ```
5. Start the agent:
   ```powershell
   python -m neuro_agent.cli run
   ```

## Optional Startup on Login (Consent Required)

```powershell
NeuroAgent.exe startup --enable
```

## Logs

Rotating logs are written to `%LOCALAPPDATA%\NeuroAudioAgent\agent.log`.

## Disconnect & Uninstall

1. Disable startup (if enabled): `NeuroAgent.exe startup --disable`
2. Clear credentials from Windows Credential Manager: `NeuroAgent.exe disconnect`
3. Revoke the device in the Neuro Audio web dashboard.
4. Delete `NeuroAgent.exe` (or the `agent\` folder) and `%LOCALAPPDATA%\NeuroAudioAgent\`.
