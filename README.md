# ClipHistory

A Windows tray app that keeps your last 50 text copies and screenshots.

Press **Ctrl+Shift+V** (or **Ctrl+Alt+V** if something else already owns the first shortcut) to open a short list near the cursor. Choose a clip and it is pasted into the window you were using, then moved to the top of the history. Opening the app shows the full list, with search, sounds, and start-with-Windows.

Copies play one of three sounds:

- **Soft copy** for a new clip that is small
- **Hard copy** for a new clip that is large (500 characters or more, or an image over 100 KB)
- **Existing copy** when that text or image is already in the history

Sounds can be turned off in the window. The same window can pause capture, clear history, or quit.

History is stored in `%APPDATA%\ClipHistory`.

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
