# Asymtek DWV / FWM Watchdog & AWFC Workflow

Automates operator reminders and Fluidmove UI navigation on Nordson ASYMTEK Spray Fluxers running **Fluidmove for Windows (`FmXP v6.1.3.147.63.11`)** on **Windows 7 SP1 (`6.1.7601`, 32-bit)**.

---

## End-to-End Flow

1. **Log Monitoring (`C:\FmXP\log\YYYYMMDD.log`)**
   - Tails today's log from EOF with midnight rollover (`200 ms` polling).
   - Only armed during **Normal Production Mode** (`Wet run; Use conveyor` and non-`PASSTHRU` program).
   - Triggers on **DWV** or hard **FWM** failures (ignoring normal FWM pressure-adjustment retries).
2. **Operator Reminder Pop-Up**
   - Shows an always-on-top reminder (`DWV FAILED` or `FWM FAILED`) with a **Confirm** button.
   - In [asymtek-awfc.json](./asymtek-awfc.json), use `{Failure}` in `title` or `instruction` for the detected type, `{Line}` for the matched log line and `{Path}` for its file. The title `{Failure|DWV / FWM} FAILED` uses the fallback in preview. See [text formatting](../../README.md#text-formatting) for custom fields.
3. **Redirect & AWFC Start (on Confirm)**
   - Clicks **`Return` (`id=1797`)** on `Run Window` (never clicks `Stop` `1792`) -> waits for `Production Window`.
   - Clicks **`Setup` (`id=1241`)** -> waits for `Setup Scripts` (`30056`) and Setup `ListBox` (`1167`).
   - When `auto_start_awfc: true` in [asymtek-awfc.json](./asymtek-awfc.json), selects and double-clicks **`Auto Flux Flowrate Calibration`** in `ListBox` `1167`.
   - For custom-drawn rows, [Windows accessibility](../../automation/accessibility.py) checks the label and screen location independently of font. If these are unavailable, [visual matching](../../automation/visual.py) checks the complete label against the visible rows. Keep the list uncovered and the whole label visible. The app checks again before double-clicking and stops if the match is missing, ambiguous or moves. It never assumes calibration is the first row.
   - A blank capture means no row detail was detected. Zero matches with visible detail means no full label matched the tested fonts and smoothing modes. For troubleshooting, photograph the full error including the row height and first three label dimensions.
4. **Post-AWFC Return to `Run Window`**
   - When `return_to_run_after_awfc: true`, watches on-screen UI dialogs for **`Auto Calibration Results`** (`#32770`) to appear and then close (after the operator reviews the results and clicks **`OK` `id=1`**).
   - Cancelling during **`Flux valve flowrate calibration`** (`&Cancel` `id=4759`) does **not** trigger a return.
   - Once `Auto Calibration Results` closes, automatically clicks **`Run` (`id=1239`)** -> **`Run Production` (`id=1228`)** -> verifies **`Run Window`** and stops there (never clicks **`Go` `1790`**).

---

## Verified Fluidmove Control IDs & Dialogs

| Screen / Dialog | Control / Title | `control_id` | Class | Notes |
|:---|:---|:---|:---|:---|
| `Run Window` | `Return` icon | `1797` | `Button` | Exits to `Production Window` |
| `Run Window` | Active program | `1310` | `Static` | Checked against `ignoredPrograms` |
| `Run Window` | `Wet` / `Use Conveyor` | `1354` / `1356` | `Button` | `BM_GETCHECK == 1` in Normal Production |
| `Production Window` | `Setup` icon | `1241` | `Button` | Opens Setup view (`30056` + `1167`) |
| `Production Window` | `Setup Scripts` | `30056` | `Button` | Presence verifies Setup view |
| `Production Window` | Setup `ListBox` | `1167` | `ListBox` | Contains `Auto Flux Flowrate Calibration` |
| `Production Window` | `Run` icon | `1239` | `Button` | Opens Run sub-menu (`1228` + `1052`) |
| `Production Window` | `Run Production` | `1228` | `Button` | Opens `Run Window` without starting run |
| Modal `#32770` | `Flux valve flowrate calibration` | `4759` (`&Cancel`) | `#32770` | Shown while AWFC is running |
| Modal `#32770` | `Auto Calibration Results` | `1` (`OK`) | `#32770` | Shown when AWFC finishes; wait for operator `OK` |

---

## Windows 7 & Fluidmove Learnings

1. **Use Pure `ctypes` (`user32.dll`), Not `pywinauto` / `pywin32`:**
   - `pywinauto` unconditionally imports `pythoncom` and `win32com`, causing PyInstaller to bundle `pyi_rth_win32comgenpy` and `pythoncom38.dll`.
   - On Windows 7 SP1 (`6.1.7601`), `pythoncom38.dll` fails at startup with `DLL load failed while importing pythoncom` before the app even reaches `main()`.
   - [Fluidmove](./fluidmove.py) uses the [shared Win32 controls](../../automation/windows.py) through standard-library `ctypes` (`user32.dll`) without `pywinauto`/`pywin32`/`pythoncom`.
2. **Bundle Windows 7 UCRT Forwarders in [build.py](../../build.py):**
   - When building on Windows 10/11 with Python 3.8.10 (32-bit), PyInstaller omits `api-ms-win-crt-*.dll`.
   - `python38.dll` and `_ctypes.pyd` do not import `api-ms-win-crt-utility-l1-1-0.dll`, but **`tcl86t.dll` and `tk86t.dll` (`_tkinter`) do**—causing `DLL load failed while importing _tkinter` on Windows 7.
   - [build.py](../../build.py) prefers the official Windows 10 SDK `Redist\...\ucrt\DLLs\x86` folder when installed, and otherwise bundles the 15 zero-import x86 forwarder stubs from `C:\Windows\SysWOW64\downlevel\api-ms-win-crt-*.dll`.
   - **Never bundle Windows 10/11's `C:\Windows\SysWOW64\ucrtbase.dll`**, because it imports Windows 10–only `api-ms-win-core-*` DLLs; the downlevel stubs safely forward to Windows 7's own `ucrtbase.dll`.
3. **Never Hardcode Coordinates:**
   - Tool PCs run at `1024×768` locally and `2560×1440` over RDP. Always locate controls dynamically by `control_id` and click the center of their live `GetWindowRect`.
4. **Physical Clicks for MFC Owner-Drawn Buttons:**
   - Fluidmove toolbar icons are `BS_OWNERDRAW` buttons that can ignore synthetic `BM_CLICK`. Always focus the window, validate cursor position + `WindowFromPoint`, and send physical `mouse_event` clicks.
   - Before reading a click target, the shared navigation code restores minimized windows and waits up to two seconds for foreground focus. Keep the desktop unlocked. Clear blocking dialogs or always-on-top overlays before retrying.
5. **UI-Only AWFC Completion Detection:**
   - Watching `Auto Calibration Results` (`#32770`) appearing and closing is simpler and more reliable than parsing AWFC pass lines from the log (avoids firmware typo variants like `insruction` and multi-die premature triggers).

### Field notes: identifying AWFC in Setup (2026-12-22)

The operator confirmed that `--preview-run` worked on the tool PC with the build that combined Windows accessibility and expanded visual matching. **No OCR installation or manual row selection was needed.** The build did not log which lookup succeeded, so the field test verifies the combined approach, not either method in isolation.

| Observation | What it means |
|---|---|
| Return and Setup worked, then `Cannot find Auto Flux Flowrate Calibration` appeared. | Navigation reached the correct page. Check `Setup Scripts` (`30056`) and the Setup list (`1167`), not the Run list (`1052`). |
| The window dump showed `ListBox text=''` even with 13 visible rows. | That field is the control caption, not the row contents. The style check confirmed owner-drawn rows without `LBS_HASSTRINGS`. Do not treat `LB_GETTEXT` results as strings for this control. |
| The first visual matcher reported `0 visual matches in 13 visible rows`. | Windows supplied row geometry, not proof that the label pixels matched. The warning did not prove another window covered the list. Offscreen tests reproduced misses by changing only the font or text smoothing. |

**Lookup order matters.** For this custom list, [Windows accessibility](../../automation/accessibility.py) reads the names and screen bounds without depending on typography. A unique name must agree with the native row position. If the provider cannot supply complete labels and bounds, [visual matching](../../automation/visual.py) compares full rows against the control font and common Windows fonts at several sizes and smoothing settings. This fallback is still sensitive to rendering differences. Neither path assumes AWFC is row one, even though it was first in the photo.

If recognition fails again, check the live Setup list before retrying. A **blank capture** means the matcher found no contrasting row detail. **Zero matches with detail** means no complete rendered label matched. Photograph the full warning, including the row height and first three label dimensions, and note whether the session was local or RDP. For multiple matches or a changed row, inspect the list rather than bypassing the guard.

The preview title `DWV / FWM FAILED` is intentional: the synthetic incident has no failure type. Live log matches show `DWV FAILED` or `FWM FAILED` individually. A successful preview does not verify live log detection or the calibration result.

---

## Building & Testing

### Run Unit Tests
```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_asymtek tests.test_visual tests.test_config tests.test_popup -v
```

### Build & Repack `OneClickReminder-asymtek-win-x86.zip`
```powershell
.\.venv\Scripts\python.exe build.py --profile asymtek
```

### Testing on the Tool PC
- **UI-only preview (no clicks / no machine actions):**
  ```cmd
  OneClickReminder.exe --preview
  ```
- **Live automation test:** Simulates the failure without monitoring the log. Confirm triggers real clicks and can start AWFC and return to `Run Window`. Use only when safe to operate the machine; log-based restart detection is inactive.
  ```cmd
  OneClickReminder.exe --preview-run
  ```
