# ClipHistory

![ClipHistory window with recent clips](docs/screenshot.jpg)

A Windows tray app, still in beta, that keeps your last 50 text copies and screenshots. Pinned clips stay when the list fills up.

Press the shortcut (Ctrl+Shift+V until you change it) to open a short list near the cursor. Choose a clip and it is pasted into the window you were using, then moved to the top of the history. Opening the app shows the full list. Each row can paste, copy, or pin. Right-click a row to delete it, with undo, or to stop capturing from that app. Hover a screenshot for a larger preview. The window reopens where you left it.

Copies play one of three sounds:

- **Soft copy** for a new clip that is small
- **Hard copy** for a new clip that is large (500 characters or more, or an image over 100 KB)
- **Existing copy** when that text or image is already in the history

The gear opens Settings, where you can follow the Windows theme or choose light or dark, change the shortcut, turn sounds on or off, start with Windows, pause capturing, or choose which apps are captured. Windows mode also follows a theme or accent change while ClipHistory is open. Switches use your Windows accent color. Clear history and Quit ask before they run.

History is stored in `%APPDATA%\ClipHistory` and locked to your Windows account. Copies from password managers are skipped until you turn that app on.

## Install

Download `ClipHistory-Setup-0.1.4.exe` from the [releases](https://github.com/amostembo/ClipHistory/releases) page. The setup wizard asks who to install for, then offers a folder that is already filled in: `C:\Program Files\ClipHistory` for everyone on the PC, or `%LOCALAPPDATA%\Programs\ClipHistory` for just you. A Start menu shortcut is created. A desktop icon is optional and left off unless you check it. Uninstall from Settings, Apps.

Windows Smart App Control blocks this download on a PC where it is turned on, including a new Windows Sandbox. The dialog has no “Run anyway” because the file is not signed by a publisher Microsoft already trusts. An installer does not change that. On the sandbox, which is thrown away when you close it, you can turn Smart App Control off under Windows Security, App & browser control, then run the setup. Leave Smart App Control on for your everyday PC.

## Run from source

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m cliphistory
```

Add `--background` to start in the tray without opening the window.

## Build the executable

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm ClipHistory.spec
```

The executable is `dist\ClipHistory.exe`.

Icons are from [Lucide](https://lucide.dev), included under `cliphistory/assets` with its license.
