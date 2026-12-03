# Windows Dynamic Island

A compact **Dynamic Island-inspired overlay for Windows 11**, built with Python and PySide6. Control music, view system statistics, and run a countdown timer from a small floating pill on your desktop.

> **Project status:** Functional Python-source application. A signed, ready-to-run Windows executable is not currently available.

## Features

- **Dark-glass floating island** with a compact 300 × 48 px collapsed pill and animated expansion.
- **System dashboard:** live CPU, RAM, and battery percentages, progress bars, and low-battery notifications.
- **Music:** current song title, artist, album artwork, Play/Pause, Previous, Next, and seeking when supported by the Windows media session.
- **Countdown timer:** select minutes and seconds, start, pause, or reset. An optional repeating alarm continues until **Reset** is pressed.
- **Activity and notifications:** prioritized activity text and temporary alerts in the collapsed pill.
- **Window controls:** drag, auto-collapse, optional Always on top, system-tray access, and Alt + F4 to quit.
- **Saved preferences:** clock format, timer sound, auto-collapse, startup at Windows sign-in, and Always on top.

## Requirements

- Windows 11.
- Python 3.14 (development version; other Python versions have not been verified).
- A supported Windows media player for music information and controls.

## Install from source

Open PowerShell:

```powershell
git clone https://github.com/aswath-07/Windows-Dynamic-Island.git
cd Windows-Dynamic-Island
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install winrt-Windows.Media.Control winrt-Windows.Storage.Streams
```

The two WinRT packages are required by `media_worker.py`. They are installed separately because the repository's current `requirements.txt` lists only PySide6 Essentials and psutil.

### Run the application

For debugging, with console output:

```powershell
.\.venv\Scripts\python.exe main.py
```

For everyday use **without a console window**:

```powershell
.\.venv\Scripts\pythonw.exe main.py
```

Keep the project directory and `.venv` in place, as the source version depends on them.

### Create a Desktop shortcut (optional)

Create a new Windows shortcut and set **Target** to the following, replacing the example directory with the actual clone location:

```text
"C:\path\to\Windows-Dynamic-Island\.venv\Scripts\pythonw.exe" "C:\path\to\Windows-Dynamic-Island\main.py"
```

Set **Start in** to your `Windows-Dynamic-Island` directory.

## Using Dynamic Island

1. Click the collapsed island to expand it and select **System**, **Music**, or **Timer**.
2. Use the Music controls when your media player supports Windows media sessions.
3. Set minutes and seconds in the Timer, then click **Start**. When the countdown finishes, press **Reset** to silence a repeating alarm (if sound is enabled).
4. Right-click the clock to access **Settings** or **Quit**.
5. If the island goes behind other windows, restore it using its **system-tray icon**.
6. Press **Alt + F4** while the island has focus to quit completely.

Settings persist through Qt's `QSettings`. The chime WAV is generated locally when needed.

## Unsigned executables and Windows security

A PyInstaller-built `DynamicIsland.exe` may be blocked by **Windows Smart App Control or an enforced application-control policy** if the executable is unsigned or lacks the required trust level. A trusted, signed executable is not currently distributed in this repository.

**Do not disable Windows security protections solely to run an unsigned build.** Use the source-based installation above on a system where you trust the code, or obtain an appropriately signed distribution.

## Project structure

```text
Windows-Dynamic-Island/
├── main.py                  # Interface, timer, settings, tray and app lifecycle
├── media_worker.py          # Windows media integration and album artwork
├── activity_manager.py      # Activity prioritization
├── notification_manager.py  # Temporary notifications
├── requirements.txt         # Core Python dependencies
└── README.md
```

## Troubleshooting

| Problem | What to check |
| --- | --- |
| `ModuleNotFoundError` for `winrt` | Install both WinRT packages from the setup commands. |
| Music information or controls are missing | Start playback in an app that exposes a Windows media session; support varies by app. |
| Timer finishes silently | Enable **Play sound when timer finishes** in Settings; also check the Windows volume mixer. |
| Island cannot be found | Check the system tray or turn Always on top back on. |
| A second instance won't open | Quit the existing instance from the tray menu or with Alt + F4. |
| An unsigned `.exe` is blocked | Use the source version; executable release needs an appropriate trust/signing method. |

## Built with

- [Python](https://www.python.org/)
- [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/)
- [psutil](https://pypi.org/project/psutil/)
- [PyWinRT](https://github.com/pywinrt/pywinrt)

## Contributing

Issues and pull requests are welcome. Test changes on Windows 11 and explain what you verified. Avoid committing `.venv/`, `build/`, `dist/`, generated audio, or personal settings.

---

*Windows Dynamic Island is an independent, Dynamic Island-inspired project and is not affiliated with Apple or Microsoft.*
