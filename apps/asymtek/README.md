# Asymtek DWV / FWM Watchdog & AWFC Workflow

Automates operator reminders and Fluidmove UI navigation on Nordson ASYMTEK Spray Fluxers running **Fluidmove for Windows (`FmXP v6.1.3.147.63.11`)** on **Windows 7 SP1 (`6.1.7601`, 32-bit)**.

---

## End-to-End Flow

1. **Log Monitoring (`C:\FmXP\log\YYYYMMDD.log`)**
   - Tails today's log from EOF with midnight rollover (`200 ms` polling).
   - Only armed during **Normal Production Mode** (`Wet run; Use conveyor` and non-`PASSTHRU` program).
   - Counts consecutive FWM misses and monitors DWV and terminal FWM errors.
2. **Operator Reminder Pop-Up**
   - A failure stays pending until the log is caught up, production has ended or aborted, and one enabled Fluidmove Run or Production window is visible without a blocking dialog. An acknowledgement alone cannot release the reminder. If production resumes or a dialog returns, the reminder hides and keeps the pending incident.
   - Shows an always-on-top reminder (`DWV FAILED` or `FWM FAILED`) with a **Confirm** button.
   - In [asymtek-awfc.json](./asymtek-awfc.json), use `{Failure}` in `title` or `instruction` for the detected type, `{Line}` for the matched log line and `{Path}` for its file. The title `{Failure|DWV / FWM} FAILED` uses the fallback in preview. See [text formatting](../../README.md#text-formatting) for custom fields.
3. **Redirect & AWFC Start (on Confirm)**
   - Confirm requires a fresh log poll and rechecks the window before navigation. Stop evidence is `Production Run Ended` or `Fluidmove Errors,Run Aborted.`. A board-level `Run Finished` does not release the guard. If blocked, confirm again after the operator has verified the machine state.
   - Clicks **`Return` (`id=1797`)** on `Run Window` -> waits for `Production Window`.
   - Clicks **`Setup` (`id=1241`)** -> waits for `Setup Scripts` (`30056`) and Setup `ListBox` (`1167`).
   - When `auto_start_awfc: true` in [asymtek-awfc.json](./asymtek-awfc.json), selects and double-clicks **`Auto Flux Flowrate Calibration`** in `ListBox` `1167`.
   - For custom-drawn rows, [Windows accessibility](../../automation/accessibility.py) checks the label and screen location independently of font. If these are unavailable, [visual matching](../../automation/visual.py) checks the complete label against the visible rows. Keep the list uncovered and the whole label visible. The app checks again before double-clicking and stops if the match is missing, ambiguous or moves. It never assumes calibration is the first row.
   - A blank capture means no row detail was detected. Zero matches with visible detail means no full label matched the tested fonts and smoothing modes. For troubleshooting, photograph the full error including the row height and first three label dimensions.
4. **Post-AWFC Return to `Run Window`**
   - When `return_to_run_after_awfc: true`, watches on-screen UI dialogs for **`Auto Calibration Results`** (`#32770`) to appear and then close (after the operator reviews the results and clicks **`OK` `id=1`**).
   - Cancelling during **`Flux valve flowrate calibration`** (`&Cancel` `id=4759`) does **not** trigger a return.
   - Once `Auto Calibration Results` closes, automatically clicks **`Run` (`id=1239`)** -> **`Run Production` (`id=1228`)** -> verifies **`Run Window`** and stops there (never clicks **`Go` `1790`**).

---

## DWV and FWM retries

Edit [asymtek-awfc.yaml](./asymtek-awfc.yaml) next to the JSON and restart OneClick.
The file accepts one positive decimal integer entry and optional # comments.
Older installations without this file default to three.

```yaml
fwmFailureLimit: 3
```

**FWM** uses the [shared failure limit](../../README.md#failure-limits) to count out-of-limits measurements for the current coat grid instruction.
Pressure adjustments and repeat messages add nothing. A pass, new calculation,
program change or new run clears the count. At the limit OneClick waits half
a second and requires another complete log poll. It attempts Stop (1792) once
only on a clear wet conveyor Run window with a permitted recipe, disabled Go
and enabled Stop. If blocked, check Fluidmove and the daily log manually.
It never retries the click or presses Go. A successful retry clears the request.
A terminal pressure or calibration error still raises a failure even before
the limit. Run end or abort after a limit stop releases the AWFC reminder.

**DWV** leaves the native dialog to the operator. Dismiss it first. OneClick
waits for run end or abort and a clear window. The delayed Result=FAIL
belongs to the original error even after the five-second cooldown.

In Syazwan's Dec 5 sample the third miss at 04:43:18.127 was followed by a
pressure error, failure summary and run end at 04:43:18.472. Other sequences
recovered after three or more misses, so a limit of three can interrupt a
later recovery. Both Dec 2 DWV errors had delayed acknowledgements.
REA 6.4.0 opened the supplied x86 executable. Disassembly shows the repeat
jump at 0x6D607A returning via 0x6D3E85 to the counter check at 0x6D3E98.
The YAML controls OneClick only. Verify the running control states on the
target build before production use.

## Prompted Setup after an AWFC failure

The supplied profile matches the common failure summary (resource 35363).
It does not maintain a list of pressure, weighing or other underlying faults.
An empty `awfcFailRegex` disables failure routing. Restart after editing the profile.

**Before using this profile, verify that Fluidmove's own script
auto-start is off on the target machine.** The v6.1.3.147.63.11 executable
contains the setting name `Auto Start Scripts in Prompted Setup Window`.
The captures do not establish its configured value. The reminder does not
read or change this machine setting.

| Setting | Applies during | Effect |
|---|---|---|
| `awfcFailRegex` | AWFC following a confirmed DWV/FWM reminder with Setup navigation enabled | Latch the failure summary. After observing the progress window and verifying all dialogs have cleared without results, open Setup → Setup Scripts → Prompted Setup in the original Fluidmove process. |
| `return_to_run_after_awfc` | After verifying the Prompted Setup dialog and task list | Click Exit when every task is checked. Wait for the three-field completion event and all dialogs to close, then use Run → Run Production and verify Run Window. |

The operator owns script execution and all dialog acknowledgements. The
reminder never clicks Run to End, Done, OK, or Go. With automatic return
disabled, routing stops at Prompted Setup. With the failure rule empty, the
original calibration-results workflow remains active.
Recovery does not apply to a standalone calibration outside the reminder's
active cycle. A new GO or a replacement confirmation cancels the old watcher.

The progress title is `Flux valve flowrate calibration`. A retry or an
instruction success clears the pending failure. `Auto Calibration Results`
takes precedence and follows the normal return path. Operator abort stops
the watcher. Closing progress alone, an unobserved progress window, or a
generic error without the summary cannot trigger recovery. Early failures
that never emit the summary may therefore require manual intervention.

Capture 4 shows message `30487` on an incomplete exit. Seeing it stops the
return. A closed window, a loaded script or a successful individual calibration
does not prove the whole script succeeded. Local logs from December 2026
show `date,time,Prompted Setup Finished` after the target script on December
5, 9 and 14. The December 30 exit at 17:46:41 instead adds
`,Not All Tasks Performed`. Any fourth field blocks the return. Syringe
change scripts share the same finish event, so it is only accepted in an
active recovery after verifying the Prompted Setup window and matching the
script load. A second script load cancels the recovery.

### Run to End and Exit

Keep the original Prompted Setup dialog in front with the whole list visible.
The operator follows its instructions and starts Run to End. OneClick checks
the script name `S932_Prompted Setup With Auto Flux Cal And Lookup Cam_V1`
against control 2510 and the loaded .pss file. It clicks `E&xit` (1) once
only if every row in 2511 shows the green check and the dialog still belongs
to the original process. If rows are clipped, scrolled or rendered differently,
review the tasks and exit manually. A clean logged exit can still trigger return.
Leave warnings, including Pot Life Expired, to the operator.

Static inspection of the supplied build maps Run to End (2512) to
`0xA01AE0`. A successful task updates its row with bitmap 321 at
`0xA01ECF`. Bitmap 322 is the empty box. The separate Exit handler
at `0xA025A0` checks completion through `0xA027E0` before calling
`0x9EF150` for a clean finish or `0x9EF1A0` for an incomplete one.
The matcher was replayed against the DLL bitmaps. No successful live
Run to End screen capture was available to verify rendering or further dialogs.

### Offline evidence, 2026-12-30

- REA 6.4.0 MCP opened the local x86 `Fluidmove.exe` with SHA-256
  `cd4a7087e53c849fc7f54e861dea773c32a5c78b29c4952378086188609a0acd`.
  REA resource evidence `ev_461e28dd8448ec6ce1ee9aa18b970e61e3826a7936ce05f91c4302068c16e997`
  contains no dialog or string-table resources. The executable references
  `FmntEngRes.dll`. REA inspected all 1,777 resources in that supplied DLL
  (evidence `ev_b0d9a9313679b41ab21a562afa851f794cc577a9758dd876295573cc1da89b2d`).
- In the executable, multiple error branches set the same flag in routine
  `0x6CC1D0`. The common path at `0x6CFDFC` formats DLL string 35363 for
  the failed instruction. The operator abort path uses 35372. Message 30480
  is a generic placeholder and cannot identify failure by itself.
- The standalone caller at `0xA125C3` branches on the calibration return
  value. Only the nonzero branch opens template 7762, `Auto Calibration Results`.
  The zero branch skips that dialog. A different caller at `0x71995E` adds
  string 35366 (procedure did not complete) to a list box on failure.
  That text is not a universal AWFC log record.
- Separate static x86 inspection with Capstone found a reference to message
  30487 at `0xA028CE`. The branch for response 1 leads to the incomplete-exit
  trace at `0xA02906`. This matches `20261230.TRC` line 28309 and
  `20261230.log` line 680. The auto-calibration results dialog constructor at
  `0x6BCC80` passes template ID 7762, confirmed by the DLL.
- In 20 supplied daily logs, 18 three-field finishes and 10 incomplete exits
  were replayed as isolated events with mocked navigation. These counts include
  other scripts. Neither a real click nor successful production was tested.
- `Flux calibration failed on Coat Grid instruction` occurs at
  `20261207.log` line 242 and `20261215.log` line 9027. Both are followed by
  a retry. The first calculated 11.35 psi outside 15–60 psi. The second
  logged no fluid dispensed and a scale stability timeout. Both reached
  success (lines 266 and 9072 respectively). The latter
  was inside a syringe-change script. The logs do not establish whether a
  person or the software initiated each retry. Do not infer a terminal
  failure from that phrase or the elapsed time alone.

Three captures on 2026-12-30 show the following states on one Fluidmove
v6.1.3.147.63.11 machine. The first capture starts with Setup already open.
This path is separate from the existing calibration list double-click.

| Capture (local time) | Active window | Identifying controls |
|---|---|---|
| 17:43:16 | Production Window, enabled | Setup Scripts button `30056` and Setup list `1167` under child dialog `59648` |
| 17:43:32 | `Run Script` (owned top-level `#32770`) | `&Prompted Setup` button `2553`, distinct from Syringe Change `2554` and ZOFFSET `2590` |
| 17:43:50 | `Asymtek Fluidmove - Prompted Setup` (owned top-level `#32770`) | Script name `2510`, task list `2511`, instructions `2515`, `&Run to End` button `2512` (observation only, stop here) |

Both dialogs belong directly to the same Production Window. The second
dialog replaces Run Script. The frame is disabled while either dialog is
open, even though the underlying Setup controls still report visible and
enabled. Check the active top-level window, owner and PID before interpreting
child IDs. Window handles and screen coordinates are specific to each session.

The last capture shows a loaded script and an operator instruction to inspect
the air-cap tubing. It does not establish readiness to run. Run to End has
the default-button style, so avoid Enter as well as clicks. The current
navigation guard blocks ordinary navigation behind both dialogs. Only the
verified Run Script dialog permits the Prompted Setup button. No AWFC failure
log rule is inferred from these captures.

## Verified Fluidmove Control IDs & Dialogs

| Screen / Dialog | Control / Title | `control_id` | Class | Notes |
|:---|:---|:---|:---|:---|
| `Run Window` | `Return` icon | `1797` | `Button` | Exits to `Production Window` |
| `Run Window` | Active program | `1310` | `Static` | Checked against `ignoredPrograms` |
| `Run Window` | `Wet` / `Use Conveyor` | `1354` / `1356` | `Button` | `BM_GETCHECK == 1` in Normal Production |
| `Production Window` | `Setup` icon | `1241` | `Button` | Opens Setup view (`30056` + `1167`) |
| `Production Window` | `Setup Scripts` | `30056` | `Button` | Presence verifies Setup view |
| `Run Script` | `&Prompted Setup` | `2553` | `Button` | Opens the operator's setup dialog |
| `Asymtek Fluidmove - Prompted Setup` | Task list | `2511` | `ListBox` | Read-only verification |
| `Asymtek Fluidmove - Prompted Setup` | Script name | `2510` | `Static` | Match the loaded script |
| `Asymtek Fluidmove - Prompted Setup` | `E&xit` | `1` | `Button` | Only after all tasks show green checks |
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
   - The Setup list uses the current row rectangle and converts its center to screen coordinates. Both clicks recheck the position. If the list scrolls or the window moves between clicks, the second click is withheld. Let the display settle and check the selection before retrying.
   - The visual fallback tries additional font sizes from 8 to 24 pixels, capped by row height. It still requires one complete matching label. A display change that clips the label can prevent a match.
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

## Read-only AWFC screen inspection

Extract `AWFC-Inspector-native-win-x86.zip` to a writable folder on the Fluidmove PC.
Run `AWFC-Inspector-native.exe` in the same interactive session, or run `python dump_awfc.py`
with Windows Python 3.8. This version uses native Windows dialogs without Tk. The inspector runs independently of the reminder.

1. Start with one visible Fluidmove Run or Production Window. Click **OK** in the inspector.
2. Keep the screen steady for three seconds and wait for **Saved**. To identify an
   unlabeled control, you can rest the pointer over it without clicking.
3. Repeat the capture for each screen the operator opens during an authorized test.
   Useful states include the failure dialog, Production, Setup, Setup Scripts and
   the prompted setup dialog. Capture intermediate dialogs separately.
4. **Stop when Run to End appears. Never press it.** Capture the visible dialog
   using the inspector's **OK**, then click **Cancel** in the inspector to exit.

Each capture creates a separate UTF-8 JSON file in `AWFC_dumps` beside the program.
Keep copied captures in that subfolder. The build treats JSON files directly inside the machine folder as profiles.
Files are created exclusively, even across restarts. The first capture finds the
Fluidmove process by title. Later captures follow that PID. Restart the inspector
if Fluidmove restarts. Only visible top-level windows in that process and their
child controls are recorded. Handles are temporary. Compare control IDs, classes,
parent relationships, visibility, enabled state, bounds and captions across steps.
Custom-drawn labels may be blank. No screenshots, log monitoring, input simulation
or equipment commands are included. Review captions for production data before sharing.
