# OneClick Reminder

OneClick Reminder follows a machine log in the signed-in operator's Windows session. The two supplied profiles use the same 32-bit EXE. Each production ZIP in `dist` contains that EXE and one editable JSON file. The app bundles Python and Tk. It needs a writable temporary directory for one-file extraction. Operators do not need to install Python, .NET or PowerShell.

## Install and check

1. Disable the old scheduled task and stop the previous installation before switching. Preserve the machine's edited JSON and daily logs. Extract the chosen ZIP to a clean local folder. Restrict changes to trusted maintainers.
2. Keep exactly one JSON beside the EXE. Set `logFile.directory` and `filePattern` for the operator account. Use doubled backslashes in JSON. The printer reads `EVENT.DAT`. The feeder reads the newest timestamped `SpecialMaterialManagerAUTOLOG_*.LOG` on the configured share.
3. From that folder run `OneClickReminder.exe --preview`. Confirm the layout and test an eight-digit ID. Exit preview from the tray before starting production. Explicit JSON booleans for `preview` and `demo` override command-line flags. Leave them null to use flags.
4. Launch `OneClickReminder.exe` and inspect **Monitoring status** from its tray menu. Verify the expected log path, then test an approved machine event. Confirm the matching records appear in the daily log. Restart after editing the JSON.
5. Run `OneClickReminder.exe --install` as the operator to register or replace the existing per-user task. Verify the task at the next logon. Registration uses Windows' built-in schtasks and whoami utilities and requires task registration permission.

| EXE argument | Behavior |
| --- | --- |
| none | Start monitoring, with one instance per session |
| `--preview` | Show a sample popup without reading the input log |
| `--demo` | Monitor the configured log with separate test records and a separate instance |
| `--install` | Register the signed-in operator's logon and hourly checks |
| `--check` | Launch only if absent, using scheduler launch logging |
| `--disable` | Disable the task without stopping the running reminder |
| `--stop` | Request an orderly stop from the same installation |
| `--kill` | Emergency termination of an unresponsive reminder, recorded in the log |

For maintenance, disable startup first to prevent a later restart. Use the same mode flags when stopping a test instance. Production hides the tray Exit command. The schedule runs only while the operator is signed in. Installation does not change global Task Scheduler history.

## Configure a popup

Use the supplied profiles under `machines` as templates. The smallest profile needs the heading, the instruction and the log to watch.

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

This shows a single Confirm button. Add `"requireWwid": true` to show the WWID field. Both production profiles explicitly enable it. Each popup defaults independently to false. To require multiple checks, supply a list of strings for `instruction`. Each gets a checkbox and a one-based position in the audit record.

**Migrating an old profile** — replace the old task objects with `instruction` text or a list of strings. Remove task IDs, `confirmText`, `actions`, `next` and `onError`. The application no longer loads Python files beside the EXE.

### Text formatting

Use the same inline tags in `title`, `instruction` and `wwidInstruction`. Tags apply only to the characters they enclose, including a single letter. For example:

```json
"instruction": "Check <size=26><b>A</b></size> and <i>B</i>.<br>Then press Confirm."
```

Use `<b>`, `<i>`, `<u>`, `<size=24>` and their closing tags. Use `<normal>…</normal>` to turn off the default bold heading or WWID prompt locally. Nest and close the tags in order. Sizes scale to the monitor. Audit titles omit styling.

| Optional field | Effect |
| --- | --- |
| `fontFamily`, `fontSize`, `titleFontSize` | Base typeface, instruction and title sizes. Defaults are Segoe UI, 19 and 36. |
| `wwidInstruction`, `wwidAutofillMinutes` | Custom WWID prompt and reuse period. The default is 30 minutes. Zero disables reuse. |
| `logsDirectory` | Custom output path relative to the EXE or absolute. Environment variables expand. |
| `correlationField` | Group pending incidents by `Line` or `Path`. |

When required, WWIDs must contain exactly eight ASCII digits. Leading zeros are preserved. Invalid edits and overlong pastes are rejected as a whole. Confirm and Enter use the same check. Confirming the same ID does not extend its reuse window. Expiry clears untouched autofill and preserves a manual edit. A confirm-only step never records a remembered ID. A debug dismissal clears reuse and ends the current chain without invoking its confirmation action.

The monitor checks for complete newline-terminated lines containing `logFile.contains`, ignoring case. It opens the file with read, write and delete sharing and closes it between polls. The default interval is 500 ms. Use `pollIntervalMs` from 100 to 60000. The supplied files use ISO-8859-1. The default encoding is UTF-8. Keep `readExisting` false to skip records present at the first successful open. A new latest file is read from its beginning. Use `selectLatestBy` set to `name` or `lastWrite` and an optional case-insensitive Python `fileRegex` to filter filenames.

A matching line creates an incident. More matches for the same pending group increment its occurrence count. Separate groups wait in arrival order. The foreground chain completes before the next queued incident. Locks and inaccessible shares are retried. Check the tray for errors. Data overwritten or rotated away between polls can be missed.

## Link popups in Python

Each [Node](reminder/workflow.py) names a popup. The root JSON supplies the text for `start`. Other names refer to entries in `steps`. The terminal `END` closes the chain. The app shows the next pending incident afterward.

Define links in Python and select the starting node by JSON filename in `workflow()` in [the application entry point](reminder/__main__.py). Rebuild after changing Python. For example, with a compiled function named `verify_station`:

```python
retry = Node("retry", action=verify_station, next=END)
retry.on_error = retry
start = Node("start", action=verify_station, next=END, on_error=retry)
```

- A normal confirmation saves the record, runs the node's optional `action(context)` and follows `next`. Return another node to branch or loop, `END` to finish or `None` to use the fixed link. Each visit waits for a new confirmation.
- An exception goes to `on_error`. Without a recovery link the app reports the error and ends that chain. A retry requires deliberate confirmation. Verify machine state before repeating an operation.
- Optional `on_detection(context)` runs once per new incident. Preview and demo skip actions and follow fixed links. Functions run serially off the UI thread. The context includes the event, incident ID, chain ID, step, title, source path, line and occurrence count.

The [example chain](examples/chain/sample.py) is compiled into the EXE. To try it in an isolated session, copy only the EXE and [checklist.json](examples/chain/checklist.json) to a clean directory. Open Command Prompt there, run `type nul > sample.log`, launch the EXE normally, wait for Listening, then run `echo START>>sample.log`. The first simulated check fails. Confirm the recovery popup to retry, return to the start and finish. No machine controls are used.

## Audit and recovery

Daily UTF-8 records default to `%LOCALAPPDATA%\OneClickReminder\logs\oneclick-reminder-yyyy-MM-dd.log`. Demo and preview have separate subfolders. Give the operator read and write access. Failed confirmation writes keep the popup and ID available for another attempt.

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

Run `build.py` without arguments for the interactive picker, or use `--profile screen-printer` for one package. Each machine has its own folder under `machines`. Tests use temporary files and briefly display test windows. Build all packages before the release tests.

Windows 7 SP1 x86 is a compatibility target. Python 3.8 is end-of-life, and PyInstaller 4.10 does not officially support Windows 7. Qualify the exact machine image, including KB2533623 or its replacement, Universal C Runtime, temporary extraction permissions, interactive scheduling, display scaling, local or network file locks and the actual machine writer. Test any machine-control code separately on a safe test station before release.
