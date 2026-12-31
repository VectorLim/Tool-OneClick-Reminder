# OneClick Reminder

OneClick Reminder follows a machine log in the signed-in operator's Windows session. Each production ZIP under `apps` contains the same 32-bit EXE, one editable machine JSON and a `scheduling` folder containing `Install.cmd` and `Host-Reminder.ps1`. The EXE bundles Python and Tk and needs a writable temporary directory for extraction. The setup scripts require Windows PowerShell with permission to run local scripts.

## Install and check

1. Disable the old scheduled task and stop the previous installation before switching. Preserve the machine's edited JSON and daily logs. Extract the chosen ZIP to a clean local folder. Restrict changes to trusted maintainers.
2. Keep exactly one JSON beside the EXE. Set `logFile.directory` and `filePattern` for the operator account. Use doubled backslashes in JSON. The printer reads `EVENT.DAT`. The feeder reads the newest timestamped `SpecialMaterialManagerAUTOLOG_*.LOG` on the configured share.
3. From that folder run `OneClickReminder.exe --preview`. Confirm the layout and test an eight-digit ID if the profile requires one. Exit preview from the tray before starting production. Explicit JSON booleans for `preview` and `demo` override command-line flags. Leave them null to use flags.
4. Launch `OneClickReminder.exe` and inspect **Monitoring status** from its tray menu. Verify the expected log path, then test an approved machine event. Confirm the matching records appear in the daily log. Restart after editing the JSON.
5. Double-click `scheduling\Install.cmd` as the signed-in operator. Press Enter for **30 minutes** or enter a whole number of minutes (1–44640). The installer replaces the operator's task and checks immediately. Run it again after upgrading, moving the folder or changing the interval. Registration requires task registration permission. If scripts are restricted, run `OneClickReminder.exe --install 30` followed by `OneClickReminder.exe --check` instead.

The task runs the EXE directly with `--check` at logon and at the selected interval while signed in. Windows skips overlapping task runs, and the EXE prevents duplicate instances. If the reminder exits, the next check starts it again. Verify at the next logon. Use one production profile per station.

| EXE argument | Behavior |
| --- | --- |
| none | Start monitoring, with one instance per session |
| `--preview` alone | Show a sample popup without reading the input log |
| `--preview-run` | Inject one match without monitoring the log. **Runs real actions**. Asymtek opens Setup only by default. Do not combine with preview or demo. |
| Asymtek `--preview-log` | Keep a preview listener running. Set `--click-awfc` and/or `--click-run-to-end` here only. **Real navigation after Confirm**. |
| Asymtek `--inject dwv`, `--inject fwm`, `--inject awfc-failure` | Separate commands append synthetic events to the preview log and exit. See the [injection sequence](apps/asymtek/README.md#injecting-failures). |
| Asymtek `--awfc-success`, `--awfc-failure`, `--click-awfc`, `--click-run-to-end` | **Real navigation after Confirm**, including when paired with `--preview`. Each click flag authorizes its named start action. See [machine preview commands](apps/asymtek/README.md#testing-on-the-tool-pc). |
| `--demo` | Monitor the configured log with separate test records and a separate instance |
| `--install [MINUTES]` | Register the signed-in operator's logon and periodic checks (default: every 30 minutes) |
| `--check` | Launch only if absent, using scheduler launch logging |
| `--disable` | Disable the task without stopping the running reminder |
| `--stop` | Request an orderly stop from the same installation |
| `--kill` | Emergency termination of an unresponsive reminder, recorded in the log |

For maintenance, disable startup first to prevent a later restart. Use the same mode flags when stopping a test instance. Production hides the tray Exit command. The schedule runs only while the operator is signed in. Installation does not change global Task Scheduler history.

## Asymtek AWFC prototype

Use `OneClickReminder-asymtek-win-x86.zip` for Fluidmove v6.1.3.147.63.11. The [profile](apps/asymtek/asymtek-awfc.json) follows today's local `C:\FmXP\log\YYYYMMDD.log` every 200 ms. It skips existing data at startup and reads a newly created, replaced, truncated or next-day file from its beginning. Keep `filePattern` as `%Y%m%d.log`. The `asymtek` settings replace `logFile.contains` for this profile.

Fluidmove uses [shared Win32 automation](automation/windows.py) through standard-library `ctypes`. It verifies the frame, control, focus and pointer position before clicking.

At startup only, the monitor can recognize a mid-lot Run Window from the recipe, Wet and Use Conveyor controls. Later production state comes from the log in file order. A wet conveyor GO or production conveyor task arms detection. Passthrough recipes, dry or single runs and prompted setup are excluded. Run end or abort disarms future detection while keeping previous matches pending. Hard DWV and FWM failures are grouped by type, with a five-second duplicate window. Set `"fwmFailureLimit": 3` in the JSON profile under `asymtek` and restart to change the [FWM abort threshold](apps/asymtek/README.md#dwv-and-fwm-retries). While automatic recovery is enabled, OneClick attempts Abort (1793) once at the limit during verified active production. It can acknowledge only the matching Run Aborted notice. After a logged limit Abort it waits for Production Run Ended, a clear window and Confirm before following the [shift escalation rules](apps/asymtek/README.md#shift-escalation). Dismiss native DWV prompts manually.

1. Follow the tool procedure for the error. OneClick holds the reminder until production has ended or aborted and Fluidmove's blocking dialogs have cleared. Acknowledging an error or finishing a single board does not end the run. Press Confirm when ready. OneClick rechecks the log and window before navigating.
2. Keep the desktop unlocked and the pointer clear. Before locating a click target, OneClick restores minimized Fluidmove windows and requests foreground focus. If Windows denies focus, a modal dialog blocks navigation or another window covers the target, OneClick stops rather than clicking through it. From Run it clicks Return (1797) and waits up to five seconds for Production. It skips Return if already there.
3. With `asymtek.click_setup_in_production_window` set to `true`, OneClick opens Setup (1241) unless already open and verifies both Setup controls within two seconds. Set it to `false` to stop on Production. A failed redirect requires another deliberate confirmation. Inspect the screen first.
4. Before the combined DWV/FWM shift threshold, with `auto_start_awfc` enabled, OneClick double-clicks Auto Flux Flowrate Calibration. Otherwise start it manually. With `return_to_run_after_awfc` enabled, OneClick normally waits for the results dialog to appear and close before returning to Run. This return sequence never clicks Stop or Go. Verify calibration separately before resuming production.
5. The [AWFC failure route](apps/asymtek/README.md#prompted-setup-after-an-awfc-failure) opens Prompted Setup after a failed calibration closes without results. Verify Fluidmove script auto-start is off before use. The operator performs the checks and starts Run to End. OneClick clicks Exit only after verifying every task check mark on the expected script. A clean finish log and cleared dialogs permit automatic return to Run Production.

By default, the first failure per 07:00 or 19:00 shift uses AWFC. From the second, Confirm opens Prompted Setup directly. Once two setups have been verified, further failures show an L2-only reminder until the shift changes. Adjust thresholds and shift timing in the Asymtek JSON profile.

With Setup navigation enabled, one Confirm covers all DWV and FWM reminders already pending. OneClick verifies the Setup list and Setup Scripts button before clearing the queue. If both are already visible on Production, it skips the Setup button. The daily log lists the additional failures under `CoveredIncidents`. A blocked or failed redirect keeps the reminders pending. New failures arriving after Confirm require their own acknowledgement. Production-only mode leaves queued reminders separate.

For offline testing, point a copy of the profile at a temporary directory, launch `--demo` and append a wet conveyor GO, a hard failure and a run end to today's log after Listening appears. Verify one reminder and no machine clicks. Before deployment, qualify the packaged EXE on a safe Windows 7 test station with an actual error dialog, both starting windows, local and RDP displays, and Setup enabled and disabled.

## Configure a popup

Use the supplied profiles under `apps` as templates. The smallest profile needs the heading, the instruction and the log to watch.

```json
{
  "title": "Inspect the station",
  "instruction": "Check <b>both</b> guards before continuing.",
  "logFile": {
    "directory": "E:\\Config",
    "filePattern": "EVENT.DAT",
    "contains": "Screen unloaded"
  }
}
```

This shows a single Confirm button. Add `"requireWwid": true` to show the WWID field. The printer and feeder profiles explicitly enable it. Each popup defaults independently to false. To require multiple checks, supply a list of strings for `instruction`. Each gets a checkbox and a one-based position in the audit record.

**Migrating an old profile** — replace the old task objects with `instruction` text or a list of strings. Remove task IDs, `confirmText`, `actions`, `next` and `onError`. The application no longer loads Python files beside the EXE.

### Text formatting

Use the same inline tags in `title`, `instruction` and `wwidInstruction`. Tags apply only to the characters they enclose, including a single letter. For example:

```json
"instruction": "Check <size=26><b>A</b></size> and <i>B</i>.<br>Then press Confirm."
```

Use `<b>`, `<i>`, `<u>`, `<size=24>` and their closing tags. Use `<normal>…</normal>` to turn off the default bold heading or WWID prompt locally. Nest and close the tags in order. Sizes scale to the monitor. Audit titles omit styling.

Use `{Name}` in `title` or any `instruction` string to insert a case-sensitive field from the first matching log event. The reader supplies `{Line}` and `{Path}`. A detector can return additional fields from `match(line)`, such as `{"Failure": "FWM", "Pressure": "42 psi"}`. Values are literal text, not formatting tags or more placeholders. Retries and later steps keep the original values.

Use `{Name|fallback}` for a missing or empty value. Without a fallback the placeholder stays visible. For example, the [Asymtek profile](apps/asymtek/asymtek-awfc.json) uses a fallback because previews have no detected failure:

```json
"title": "{Failure|DWV / FWM} FAILED",
"instruction": "Perform <b>Auto Flux Flowrate Calibration (AWFC)</b> after the <b>{Failure|DWV / FWM}</b> failure before resuming production."
```

| Optional field | Effect |
| --- | --- |
| `fontFamily`, `fontSize`, `titleFontSize` | Base typeface, instruction and title sizes. Defaults are Segoe UI, 19 and 36. |
| `wwidInstruction`, `wwidAutofillMinutes` | Custom WWID prompt and reuse period. The default is 30 minutes. Zero disables reuse. |
| `logsDirectory` | Custom output path relative to the EXE or absolute. Environment variables expand. |
| `correlationField` | Group pending incidents by `Line` or `Path`. |

When required, WWIDs must contain exactly eight ASCII digits. Leading zeros are preserved. Invalid edits and overlong pastes are rejected as a whole. Confirm and Enter use the same check. Confirming the same ID does not extend its reuse window. Expiry clears untouched autofill and preserves a manual edit. A confirm-only step never records a remembered ID. A debug dismissal clears reuse and ends the current chain without invoking its confirmation action.

The monitor checks for complete newline-terminated lines containing `logFile.contains`, ignoring case. It opens the file with read, write and delete sharing and closes it between polls. The default interval is 500 ms. Use `pollIntervalMs` from 100 to 60000. The supplied files use ISO-8859-1. The default encoding is UTF-8. Keep `readExisting` false to skip records present at the first successful open. A new latest file is read from its beginning. Use `selectLatestBy` set to `name` or `lastWrite` and an optional case-insensitive Python `fileRegex` to filter filenames.

### Failure limits

For a plain text log, add these fields inside `logFile` to trigger on the third failure.

```json
{
  "contains": "Inspection failed",
  "failureLimit": 3,
  "resetContains": "Inspection passed"
}
```

Only the third failure reaches the popup queue and any configured `on_detection` action.
Further failures are ignored until a pass. A pass also clears a partial count.
Unrelated lines leave the count unchanged. Both markers ignore case and the reset
marker takes precedence. Replacing or truncating the file starts a new count.

Omit `resetContains` to trigger every N matches. The default limit is 1.
A reset affects future matches and leaves existing reminders pending.

Python detectors can use one [FailureLimit](reminder/workflow.py) per independent
failure type. Call `fail()` for each failed attempt, use its first true result to
emit a match, and call `reset()` on success. For deferred automation, check
`reached` when the action can run. Asymtek uses this for FWM with its existing
JSON limit. DWV and terminal errors still bypass the count.

A match that reaches the queue creates an incident. More matches for the same pending group increment its occurrence count. Separate groups wait in arrival order. The foreground chain completes before the next queued incident. Locks and inaccessible shares are retried. Check the tray for errors. Data overwritten or rotated away between polls can be missed.

## Link popups in Python

Each [Node](reminder/workflow.py) names a popup. The root JSON supplies the text for `start`. Other names refer to entries in `steps`. The terminal `END` closes the chain. The app shows the next pending incident afterward.

Keep machine-specific Python beside its JSON in `apps/<machine>/`. The [Asymtek app](apps/asymtek/__init__.py) owns its settings, detection, grouping and AWFC decisions. Printer and feeder need only their JSON profiles.

For a new automated app, subclass [Automation](automation/__init__.py) in its detector, implement `start()` and `match(line)`, and pass settings and a UI adapter to the base constructor. The default confirmation calls `ui.redirect(guard, record)`. Call `guard()` before navigation and each click. Override `check_ready()` for machine interlocks or `on_confirm()` for additional steps. The shared workflow handles audit records, retry on confirmation failure and the fresh-log check. `--preview-run` uses the same match and action handlers with synthetic `Line` and `Path` values, skipping only the log monitor and fresh-poll wait. No app-specific flag handling is needed.

For Win32 controls, subclass [Navigation](automation/windows.py) as in [Fluidmove](apps/asymtek/fluidmove.py). Define the application title, page markers, modal warning and allowed button routes; keep machine-specific control ID validation in the app.

For owner-drawn ListBoxes without stored strings, `double_click_item` first queries [Windows accessibility](automation/accessibility.py) for row names and bounds. This lookup is independent of fonts and requires no OCR or additional software. If the control cannot expose complete labels and locations, [visual label matching](automation/visual.py) reads only the visible list client area in memory. It requires a unique full-row match and never saves or uploads pixels. Unsupported fonts, clipped rows or covered labels can prevent visual recognition.

Register compiled settings or filename-based workflows in [apps/__init__.py](apps/__init__.py). The shared `reminder/` package handles log I/O, popup rendering, incident queues, action execution and auditing. Rebuild after changing Python. The EXE includes registered Python modules.

For example, with a compiled function named `verify_station`:

```python
retry = Node("retry", action=verify_station, next=END)
retry.on_error = retry
start = Node("start", action=verify_station, next=END, on_error=retry)
```

- A normal confirmation saves the record, runs the node's optional `action(context)` and follows `next`. Return another node to branch or loop, `END` to finish or `None` to use the fixed link. Each visit waits for a new confirmation.
- An exception goes to `on_error`. Without a recovery link the app reports the error and ends that chain. A retry requires deliberate confirmation. Verify machine state before repeating an operation.
- Optional `on_detection(context)` runs once per new incident. Preview and demo skip actions and follow fixed links. Functions run serially off the UI thread. The context includes the event, incident ID, chain ID, step, title, source path, line and occurrence count.

## Audit and recovery

Daily UTF-8 records default to `oneclick-reminder-yyyy-MM-dd.log` beside the EXE. Demo and preview have separate subfolders. Give the operator permission to create and write logs there. Remove `logsDirectory` from older JSON files to use this default; keep `logFile.directory` for the machine input. Failed confirmation writes keep the popup and ID available for another attempt.

Match `POPUP` and `State=ON` to the same incident's `RESOLVED`, `DISMISSED` or `INTERRUPTED` record with `State=OFF`. A resolution confirms one popup. Follow the chain ID, step names and action records to see the complete sequence. The next startup marks unmatched open popups `UNRESOLVED` once, including compatible older records. It does not replay machine commands or reconstruct an interrupted chain.

## Build and test on Windows

Use a 32-bit CPython 3.8.10 interpreter with Tk. For example, using uv on the build PC from the repository root:

```powershell
uv python install cpython-3.8.10-windows-x86-none --install-dir .build-tools --no-bin
uv venv --python .\.build-tools\cpython-3.8.10-windows-x86-none\python.exe .venv
uv pip install --python .\.venv\Scripts\python.exe -r requirements-build.txt
.\.venv\Scripts\python.exe build.py --all
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Run `build.py` without arguments for the interactive picker, or use `--profile screen-printer` for one package. Each machine has its own folder under `apps`, and `build.py` writes each packaged ZIP directly into that folder. Tests use temporary files and briefly display test windows. Build all packages before the release tests.

Windows 7 SP1 x86 is a compatibility target. Python 3.8 is end-of-life, and PyInstaller 4.10 does not officially support Windows 7. Qualify the exact machine image, including KB2533623 or its replacement, Universal C Runtime, temporary extraction permissions, interactive scheduling, display scaling, local or network file locks and the actual machine writer. Test any machine-control code separately on a safe test station before release.
