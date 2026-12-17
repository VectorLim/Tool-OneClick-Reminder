# OneClick Reminder

OneClick Reminder follows a machine log in the signed-in operator's Windows session. The two supplied profiles use the same 32-bit EXE. Each production ZIP in `dist` contains that EXE and one editable JSON file. The app bundles Python and Tk. It needs a writable temporary directory for one-file extraction. Operators do not need to install Python, .NET or PowerShell.

## Install and check

1. Disable the old scheduled task and stop the previous installation before switching. Preserve the machine's edited JSON and daily logs. Extract the chosen ZIP to a clean local folder. Restrict changes to trusted maintainers.
2. Keep exactly one JSON beside the EXE. Set `logFile.directory` and `filePattern` for the operator account. Use doubled backslashes in JSON. The printer reads `EVENT.DAT`. The feeder reads the newest timestamped `SpecialMaterialManagerAUTOLOG_*.LOG` on the configured share.
3. From that folder run `OneClickReminder.exe --preview`. Confirm the layout and test an eight-digit ID. Exit preview from the tray before starting production. Explicit JSON booleans for `preview` and `demo` override command-line flags. Leave them null to use flags.
4. Launch `OneClickReminder.exe` and inspect **Monitoring status** from its tray menu. Verify the expected log path, then test an approved machine event. Confirm the matching records appear in the daily log. Restart after changing JSON or action files.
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

The root JSON is the first popup, named `start`. The production profiles under `machines` are editable examples. One manual task needs no checkbox. With several tasks, check each row. Instructions support bold, italic, underline and line breaks via `strong`, `b`, `em`, `i`, `u` and `br` tags.

| Field | Effect |
| --- | --- |
| `title`, `tasks` | Heading and list of objects with unique `id` and `instruction` |
| `requireWwid` | Defaults to true. False hides the WWID row and instruction and logs `WWID=NONE`. |
| `wwidInstruction` | Prompt above the entry field |
| `wwidAutofillMinutes` | Fixed reuse period, default 30. Zero disables reuse. |
| `confirmText` | Button caption, default Confirm |
| `fontFamily`, `fontSize`, `titleFontSize` | Base typeface and sizes, adapted to the monitor |
| `logsDirectory` | Custom output path, relative to the EXE or absolute. Windows environment variables expand. |
| `correlationField` | Optional `Line` or `Path` for grouping pending incidents |

When required, WWIDs must contain exactly eight ASCII digits. Leading zeros are preserved. Invalid edits and overlong pastes are rejected as a whole. Confirm and Enter use the same check. Confirming the same ID does not extend its reuse window. Expiry clears untouched autofill and preserves a manual edit. A confirm-only step never records a remembered ID. A debug dismissal clears reuse and ends the current chain without invoking its confirmation action.

The monitor checks for complete newline-terminated lines containing `logFile.contains`, ignoring case. It opens the file with read, write and delete sharing and closes it between polls. The default interval is 500 ms. Use `pollIntervalMs` from 100 to 60000. The supplied files use ISO-8859-1. The default encoding is UTF-8. Keep `readExisting` false to skip records present at the first successful open. A new latest file is read from its beginning. Use `selectLatestBy` set to `name` or `lastWrite` and an optional case-insensitive Python `fileRegex` to filter filenames.

A matching line creates an incident. More matches for the same pending group increment its occurrence count. Separate groups wait in arrival order. The foreground chain completes before the next queued incident. Locks and inaccessible shares are retried. Check the tray for errors. Data overwritten or rotated away between polls can be missed.

## Link popups and actions

See [the example profile](examples/chain/checklist.json) and [its offline Python action](examples/chain/sample.py). Each step has its own title, tasks, button caption, actions and transitions. A step inherits the root WWID requirement and prompt unless overridden. All targets are validated at startup.

| Setting | Behavior |
| --- | --- |
| `"next": "verify"` | Show the named popup after confirmation |
| `"next": "start"` | Return to the first popup without waiting for another log entry |
| `"next": null` or omitted | End this chain |
| `"next": {"repeat": "start", "done": null}` | Route using the string returned by the confirmation function |
| `"onError": "retry"` | Show a named recovery popup if the confirmation action raises or returns an unknown route |

A recovery popup is an ordinary step. Give it a Retry button, choose the function to call and set its own success and error routes. A self-link waits for the operator each time. No failed click is retried automatically. Without an error route the app reports the error and ends the chain. The preceding confirmation stays saved. Review machine state before retrying any operation that may already have succeeded.

To try the example, copy the EXE, `checklist.json` and `sample.py` together into an empty test folder. Open Command Prompt there. Ensure the production session is stopped or use an isolated test session. Create an empty input with `type nul > sample.log`, launch the EXE normally, wait until the tray shows it is listening, then run `echo START>>sample.log`. Confirm the first popup with a test ID. The next check deliberately fails, Retry returns to the first popup, and the next check finishes. The sample makes no machine calls. Use `--stop` afterward.

### Add a machine function without rebuilding

Place a trusted Python 3.8 file beside the EXE. Reference its filename and function in the relevant popup's JSON. For example, merge this property into the root object.

```json
"actions": {
  "onDetection": "controls.py:detected",
  "afterConfirmation": "controls.py:verify"
}
```

Either function can be omitted. The loader resolves only explicitly named adjacent files. These are executable Python modules with operator privileges. Keep module initialization free of side effects. The EXE provides its bundled modules, including ctypes. Third-party libraries and arbitrary standard-library modules may require a new build.

Each synchronous function accepts one immutable context with `event`, `incident_id`, `chain_id`, `step`, `title`, `path`, `line` and `occurrences`. Functions run sequentially on a background worker. Return a route name for a mapped next step. A fixed link ignores the return value. Raise an exception on failure. Check the intended machine window and its current state before acting, bound waits and verify the outcome.

- Root `onDetection` runs once per new incident. Its return value is ignored and errors appear in Monitoring status. Use a confirmation function for branching.
- `afterConfirmation` runs only after a successful normal save. Each loop visit has a distinct incident ID under the original chain ID.
- Preview and demo skip imports and machine actions. Fixed links still work. A branch requiring an action result ends the test chain.
- When packaging an action profile, keep its Python files beside the source JSON. The builder includes only referenced modules, once each.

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
