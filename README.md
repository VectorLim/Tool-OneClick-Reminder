# OneClick Reminder

The Windows tray app subscribes to machine faults in the operator’s desktop session. A matching event opens a red reminder centered on the monitor containing the pointer, at 75% of its width and height. The centered **ATTENTION** banner swaps red and white every 0.8 seconds. In Windows high-contrast mode it uses steady system colors. The reminder stays on top while incidents are pending and ignores ordinary close and minimize commands. When multiple errors arrive at the same time, subsequent alerts stack behind the active window in arrival order. **Confirm** saves one resolution and advances to the next alert with the WWID automatically pre-filled. The reminder hides after the last incident is cleared. Exiting the app clears the in-memory queue.

## Production setup on Windows x64

1. Extract the correct `OneClickReminder-<machine>-win-x64.zip` into an empty `C:\OneClickReminder` folder. Keep the supplied files together. The runtime is included. Only trusted maintainers should be able to change the files.
2. Verify the single JSON beside the EXEs matches your machine. Keep backups in a different folder.
3. Open the selected JSON in Notepad. Check `logFile.directory` and `filePattern`. The screen printer uses `E:\\Config` and `EVENT.DAT`. For the feeder, use a folder the operator can read. Set `wwidAutofillMinutes` and `wwidInstruction`, then save. Double each backslash in JSON paths.
4. Sign in as the operator. Open PowerShell in `C:\OneClickReminder` and run `.\OneClickReminder.exe --preview`. Check the wording, enter an eight-digit test ID and confirm. Right-click the tray icon and choose **Exit** before starting production. Preview has separate records and does not test machine connectivity.
5. Double-click `OneClickReminder.exe`. Right-click its tray icon and select **Monitoring status**. Check that the correct log is accessible and there are no warnings. At the next approved machine event, complete the task, verify the WWID and confirm. Check the records below. Existing log lines are skipped on startup.
6. Run `.\scripts\Register-OperatorLogon.ps1` under the operator account to enable automatic startup and hourly checks. You need permission to register a scheduled task. At the next sign-in, check the tray icon and **Monitoring status** again.

### Application settings

Keep exactly one machine JSON beside both EXEs. For the screen printer, edit **DEK_Squeegee_Removal_Reminder.json** in the installation folder. The reminder reads it at startup. Save and restart after changes. No rebuild or task registration is needed. The app reports missing, ambiguous or invalid configuration at startup. Subfolders and the old --config argument do not select a profile.

To change the reminder output folder, replace the existing logsDirectory line in that file with the following line, retaining the other fields.

    "logsDirectory": "D:\\OneClickReminder\\Logs",

| Field | Effect |
| --- | --- |
| logsDirectory | Daily output and recovery folder, also used for emergency stop records. Relative paths start at the EXE folder. Windows environment variables are expanded. The default is %LOCALAPPDATA%\OneClickReminder\logs. |
| logFile.directory | Machine input folder to monitor, such as E:\\Config. |
| demo | Overrides --demo, including explicit false. |
| preview | Overrides --preview, including explicit false. Leave null to allow the setup preview command. |

Omit optional settings or use null for the three application fields to retain defaults and command-line modes. Custom output folders use demo and preview subfolders for test runs. Give the operator read and write access. Recovery reads only the selected directory. Move previous daily logs there before restarting if continuity is needed.

### Manage automatic startup

Open PowerShell in `C:\OneClickReminder` as the operator. Keep the script and EXE in place after setup.

| Action | Command |
| --- | --- |
| Install, update or re-enable | `.\scripts\Register-OperatorLogon.ps1` |
| Check now and start if missing | `.\scripts\Register-OperatorLogon.ps1 -Check` |
| Disable logon and hourly checks | `.\scripts\Register-OperatorLogon.ps1 -Disable` |
| Preview the task without changing anything | `.\scripts\Register-OperatorLogon.ps1 -WhatIf` |

The task checks at operator sign-in and every hour starting one hour after registration. It runs only while the operator is signed in. An existing app in that session is left alone, including one started manually. Close preview before running production. A restart can take up to an hour after a stop. The startup log shows `launch=scheduler` for launches through the check command. Skipped checks leave the log alone.

Installation also enables **Task Scheduler Library → History** for all tasks on the computer. If Windows denies access, the task remains installed. An administrator can open Task Scheduler and choose **Enable All Tasks History** once. Check the operator task's History tab for future runs, including checks that found the app already running. Disabling one task leaves global history unchanged.

Disabling leaves the current app running. For maintenance, disable the task before stopping the app. After maintenance run the install command again, then use `-Check` to start immediately. Each operator has their own task in Task Scheduler Library named `OneClickReminder-<Windows SID>`.

### Check a confirmation

Paste `%LOCALAPPDATA%\OneClickReminder\logs` into File Explorer or open the configured logsDirectory. Match the same `Incident` ID across the daily files. The active checklist starts with `POPUP` and `State=ON`. A successful confirmation ends with `RESOLVED`, `State=OFF`, the submitted WWID and duration. Preview uses the `preview` subfolder. A queued background window becomes active only when it reaches the front.

Debug dismissal records `DISMISSED` with `WWID=DEBUG`. An orderly exit with an active reminder records `INTERRUPTED` with `WWID=NONE`. Neither identifies an operator.

**After a crash or power loss**, the next startup checks prior daily logs for a popup ON without a matching OFF. Search the new daily log for `UNRESOLVED | Abrupt stop suspected`. It records the original incident ID, error and start time, with `StoppedAt=UNKNOWN` and `WWID=NONE`. The line timestamp is when the gap was detected. Its `State=OFF` closes the record once without claiming the task was completed. Only `RESOLVED` means a normal confirmation. Recovery requires the original log files and does not reopen the old checklist.

If the log is locked or unavailable during confirmation, the popup stays open with the entered WWID. Check folder access, close any program locking the log, and press **Confirm** again. Any pending ON is retried with its original timestamp. If startup cannot read the logs, check **Monitoring status** and restart after restoring access.

## Install and try it

Keep the machine JSON and any supplied `tasks` folder beside the EXE. Demo files, examples and diagnostic scripts in this section are available in the full developer `dist` folder. Restrict write access to trusted maintainers because checker DLLs run with operator permissions.

For a laptop test, use a separate copy of the developer build with only **examples\laptop-demo.json** copied beside the EXE and the supplied tasks folder in place. Start OneClickReminder.exe --demo. Once the tray status shows Listening, launch and close Windows PowerShell 5.1, for example by running `powershell.exe -NoProfile -NonInteractive -Command exit`. Event 400 opens the popup and event 403 verifies the task. Enter a test WWID and confirm. This demonstration uses an uncorrelated process lifecycle signal and stores test records separately under `%LOCALAPPDATA%\OneClickReminder\demo`. Exit the demo from its tray menu after testing.

To check the layout without a machine, run OneClickReminder.exe --preview. It opens the reminder from the adjacent profile and saves preview confirmations separately.

For Windows Event Log faults, adapt `examples/machine-fault.json`. The example uses illustrative vendor IDs. Run `OneClickReminder.exe` and open **Monitoring status** from the tray to review access and configuration warnings. Restart after changing workflows or DLLs.

### Special Material Manager feeder reminder

When the latest log contains `Set event 'Feeder Loaded (1011)'`, the reminder shows **Please Teach the Feeder after slot in**. Because it has a single manual task, no checkbox click is required — the operator enters an eight-digit WWID and confirms. Change the log share in `feeder-loaded.json`.

The app selects only the newest `SpecialMaterialManagerAUTOLOG_yyyyMMddHHmmss.LOG` file by its filename timestamp (for example, `SpecialMaterialManagerAUTOLOG_20261204101240.LOG`). It starts at the end of the current file, so earlier lines do not open reminders. When a newer timestamped file appears, older files are treated as obsolete and are not read again; the new current file is read from its start. Every 500 ms the app briefly opens the current file with read/write/delete sharing, reads new lines, then closes it. It does not keep a handle between polls, so it will not block a machine that opens the log exclusively to write. If a write lock is active at a poll, the app reports it in Monitoring status and retries on the next poll; it continues from its previous position.

The app can only see lines that the machine has flushed to the share. This reminder is a manual checkbox and cannot confirm that the teach was done.

To check whether Windows Event Viewer receives the same message, note a log line time and run this as administrator on the machine:

```powershell
.\scripts\Test-WindowsEventLog.ps1 -At '2026-12-04 08:40:16'
```

Add `-ComputerName 172.21.206.144` to query remotely. This requires remote Event Log permission. A match prints the log name, provider, event ID and XML needed for a Windows Event Log trigger. If nothing matches, the message is probably not in any readable Windows Event Log.

If the EXE is in a different folder, pass `-ExePath 'C:\Path\OneClickReminder.exe'` when installing the task. In normal production mode the system tray menu hides **Exit** so operators cannot close the app from the tray (it remains available in `--demo` and `--preview` modes). To stop a running instance for maintenance, run `.\scripts\Stop-OneClickReminder.ps1`. As an emergency backup if the reminder app becomes unresponsive, run `KillOneClickReminder.exe` — it terminates only `OneClickReminder` processes and logs the kill event to the daily log.

## Operator confirmation

Every error requires exactly eight digits (0–9). Older `requireWwid` settings are ignored. Always check the editable WWID before confirming. The app records the submitted number without authenticating the operator.

Set these fields at the top level of each machine JSON, alongside `title`. Restart after editing.

```json
{
  "wwidAutofillMinutes": 30,
  "wwidInstruction": "Please resolve accordingly and enter your 8-digit WWID before continuing."
}
```

These are the defaults. The instruction is plain text above the input. Use a whole number of minutes or 0 to disable reuse. The first successful confirmation starts a fixed window. Confirming the same WWID again does not extend it. A different confirmed WWID starts a fresh window. The active profile sets the time limit. Expiry clears untouched autofill even on an open popup and preserves manual edits. Restarting clears the remembered ID.

Errors with a single manual task do not require clicking the task before confirming. Errors with multiple tasks show a checkbox on each manual task row. Clicking anywhere on the row marks the task complete and turns the row green. Every required task and automatic verification must be complete for normal confirmation.

The reserved debugger code dismisses only the current checklist, even with pending or unavailable checks. It cancels outstanding checks and clears WWID reuse. This is a shared code with no separate debugger identity check.

The app writes one log per day. Each RESOLVED entry includes the submitted WWID, incident ID, error title, duration, event time and identifiers, correlation, occurrence count and task outcomes. Existing CSV history is left untouched. By default, daily log files under `%LOCALAPPDATA%\OneClickReminder\logs\oneclick-reminder-yyyy-MM-dd.log` (a new file is created each day) record startup, configuration warnings, popup timestamps (`POPUP`), operator resolutions (`RESOLVED` with WWID, timestamp, and duration), debug dismissals (`DISMISSED`), interrupted and unresolved popups, exit, and `KillOneClickReminder.exe` kill events.

## Error and task files

Set `"fontFamily": "Segoe UI"` and `"fontSize": 20` at the top level of a workflow JSON to change the typeface and base size in points. These are the defaults for existing files. Choose a font installed on the operator PC. The active workflow sets the reminder’s typography: task instructions scale up (1.6× base size) for readability on small production-floor screens, and the attention banner uses twice the base size. Restart the app after editing the JSON.

In `title`, `details`, and task `instruction`, use `<b>` or `<strong>` for bold, `<i>` or `<em>` for italics, `<u>` for underline, and `<br>` for a line break. Tags can be nested. For example, `"instruction": "Inspect the <b>feeder latch</b>.<br>Then press <i>Ready</i>."` The active checklist displays the formatting. Queue entries and log titles use the readable text. Use `&lt;` and `&gt;` for literal angle brackets. Other tags appear as literal text.

- Each error supplies `id`, `title`, exactly one source (`trigger` or `logFile`) and at least one task with `id` and `instruction`. Optional `details` appear below the active error. Windows signatures use `channel`, `provider`, `eventId` and optional exact named `EventData` matches in `fields`.
- `logFile` uses `directory`, `filePattern` (filename or wildcard such as `MISManager.LOG` or `SpecialMaterialManagerAUTOLOG_*.LOG`) and exact single-line `contains` text. Optional settings are `fileRegex` (case-insensitive filename filter), `selectLatestBy` (`name`, default, or `lastWrite`), `pollIntervalMs` (100–60000, default 500), `encoding` (default `utf-8`) and `readExisting` (default `false`). Log-file reminders support manual tasks.
- Set `correlationField` when multiple stations or incidents can raise the same error. The trigger and subsequent Windows events must contain the same named field and value. Without it, repeats for the whole workflow share one pending checklist.
- Omit `checker` to show a manual checkbox. A missing DLL also gives a manual checkbox and a warning. A broken or failing DLL shows **Verification unavailable**.
- Use `checker: "windows-event.dll"` with a `completion` signature and optional intermediate `detection` signature. Events must arrive in order after the fault. The DLL extension is optional. Queued incidents also receive live evidence.

Windows Event Log supplies the event records directly. Named fields are read in memory.

## Build or extend

### Package one machine

From the project root, run the command you need. Both scripts search the subfolders of `machines` and show a numbered list of JSON files.

```powershell
.\Package.ps1    # Package using the existing EXEs
.\Publish.ps1    # Rebuild and package the selected profile
```

Enter the number beside the file you want. To narrow the list, type part of the folder or filename, such as `feeder`, then choose a number from the filtered list. Press Enter to reset the list or type `Q` to cancel before building or packaging.

The ZIP contains the selected JSON at its root beside both EXEs, the setup and stop scripts, this guide and any required checker DLLs. A missing checker stops packaging. The first folder under `machines` identifies the output `bin\OneClickReminder-<machine>-win-x64.zip`.

Packaging uses the existing EXEs in dist and the selected profile as saved. No SDK is needed. To update an installed reminder, edit its adjacent JSON directly and restart it.

### Rebuild after code changes

Publishing needs the .NET 10 SDK on Windows. If only the runtime is on PATH, the script checks the last build for an available SDK. You can also specify `-Dotnet "C:\path\to\dotnet.exe"`. Publishing one profile places its JSON beside the EXEs in `dist` and saves any replaced profile as a `.bak` file.

For automation, pass `-Profile` to either script to skip the menu. Use `.\Publish.ps1 -All` for the previous batch mode, which requires at most one profile per machine.

```powershell
dotnet run --project .\tests -c Release
.\Publish.ps1 -Profile .\machines\screen-printer\DEK_Squeegee_Removal_Reminder.json
.\tests\Check-OperatorTask.ps1
.\tests\Check-Package.ps1
```

The shared build goes in dist. Publishing with -Profile also copies that JSON into dist for direct testing. Back up any local edits before republishing. A full build creates machine ZIPs without choosing a default machine for dist. Extract a ZIP to run it.

To add a checker, copy the `tasks/windows-event` project, give the project a unique name and implement one public `ITaskChecker` with a parameterless constructor. Keep operator instructions in the workflow JSON. `VerifyAsync` runs on a background worker per task and incident. It receives the task definition, fault and a stream of matching post-fault events. Return only after positive evidence, honor cancellation and throw on failure. Use .NET runtime libraries or bundle additional dependencies with your checker. Build the checker project, copy its DLL into the deployed `tasks` folder and reference its filename in JSON. The deployed EXE can be reused.

## Qualify the machine

Capture an actual fault and recovery under the operator account. Inspect Event Viewer’s **Details → XML** for the provider, channel, ID and incident fields. Verify that the evidence proves the step. Use a manual reminder when evidence is unavailable.

Measure fault onset to visible popup or list update over repeated trials, including overlapping faults. The pilot target is **500 ms at the 95th percentile**. Measure source publication and app response separately. If the source publishes late, the machine needs a faster supported notification interface. Monitoring covers new events while subscribed. Failed channels retry every five seconds. Events during downtime may be missed.
