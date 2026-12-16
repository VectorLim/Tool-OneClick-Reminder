using System.ComponentModel;
using System.Diagnostics;
using OneClickReminder;
using OneClickReminder.Killer;

internal static class Tests
{
    private sealed class Clock : TimeProvider
    {
        public long Seconds;
        public DateTimeOffset UtcNow = new(2026, 12, 11, 8, 0, 0, TimeSpan.Zero);
        public override long TimestampFrequency => 1;
        public override long GetTimestamp() => Seconds;
        public override DateTimeOffset GetUtcNow() => UtcNow;
        public override TimeZoneInfo LocalTimeZone => TimeZoneInfo.Utc;
    }

    private static int _checks;
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
        _checks++;
    }

    private static void Wait(Func<bool> ready)
    {
        var timer = Stopwatch.StartNew();
        while (!ready())
        {
            Application.DoEvents();
            if (timer.Elapsed.TotalSeconds > 5) throw new TimeoutException();
            Thread.Sleep(5);
        }
    }

    private static MachineEvent Event(int id, long seq, string station = "A") =>
        new("Test", "Vendor", id, seq, DateTimeOffset.UnixEpoch,
            new Dictionary<string, string> { ["Station"] = station });

    private static void CheckSettings(string app)
    {
        string file = Path.Combine(app, "machine.json");
        void Reject(string reason)
        {
            try { AppSettings.Load<Workflow>(app, []); throw new Exception(reason); }
            catch (InvalidDataException ex) { Check(ex.Message.Contains(app), reason); }
        }
        Reject("Require a JSON beside the executable, even with a profile in the working directory");
        foreach (string content in new[] { "{", "{}", """{"logDirectory":"typo"}""" })
        {
            File.WriteAllText(file, content);
            Reject("Reject invalid profiles");
        }
        const string profile = """
            {"title":"First","logsDirectory":"records","demo":false,"preview":false,
             "trigger":{"channel":"Test","provider":"Vendor","eventId":1},
             "tasks":[{"id":"inspect","instruction":"Inspect"}]}
            """;
        File.WriteAllText(file, profile.Replace("records", ""));
        Reject("Reject empty output path");
        File.WriteAllText(file, profile.Replace("\"id\":", "\"typo\":1,\"id\":"));
        Reject("Reject unknown fields inside tasks");
        File.WriteAllText(file, profile);
        var first = AppSettings.Load<Workflow>(app, ["--demo", "--preview", "--config", "other"]);
        Check(!first.Demo && !first.Preview && first.Logs == Path.Combine(app, "records") &&
            first.Profile.Title == "First" && first.FilePath == file, "JSON wins over arguments");
        Check(AppSettings.Load<AppSettings>(app, []).Logs == first.Logs, "Stop tool reads the same profile");
        File.WriteAllText(file, profile.Replace("records", "changed").Replace("First", "Second"));
        var next = AppSettings.Load<Workflow>(app, []);
        new DailyLogger(next.Logs, "Test").Info(next.Profile.Title);
        Check(File.ReadAllText(Directory.GetFiles(Path.Combine(app, "changed"), "*.log").Single()).Contains("Second"),
            "Reloading an edited profile changes both workflow and actual log destination");
        File.WriteAllText(file, profile.Replace("records", "%TEMP%").Replace("\"preview\":false", "\"preview\":true"));
        Check(AppSettings.Load<Workflow>(app, []).Logs == Path.Combine(Path.GetFullPath(Path.GetTempPath()), "preview"),
            "Custom preview logs stay separate");
        File.WriteAllText(file, profile.Replace("\"records\"", "null").Replace("false", "null"));
        Check(AppSettings.Load<Workflow>(app, ["--demo"]).Logs ==
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "OneClickReminder", "demo", "logs"),
            "Default demo layout is preserved");
        File.Copy(file, Path.Combine(app, "extra.json"));
        Reject("Reject ambiguous profiles");
    }

    [STAThread]
    public static void Main()
    {
        string dir = Directory.CreateTempSubdirectory().FullName;
        try
        {
            CheckSettings(Directory.CreateDirectory(Path.Combine(dir, "app")).FullName);
            File.WriteAllText(Path.Combine(dir, "workflow.json"), """
            {
              "title":"<b>Jam</b>, \"A\"", "fontFamily":"Arial", "fontSize":18, "requireWwid":false, "correlationField":"Station",
              "wwidInstruction":"Check the station & enter your eight-digit WWID to confirm.", "wwidAutofillMinutes":2,
              "trigger":{"channel":"Test","provider":"Vendor","eventId":1},
              "tasks":[
                {"id":"inspect","instruction":"Inspect <strong><em>A</em></strong><br>then <u>B</u>", "checker":"missing"},
                {"id":"recover","instruction":"Recover","checker":"windows-event.dll",
                 "detection":{"channel":"Test","provider":"Vendor","eventId":2},
                 "completion":{"channel":"Test","provider":"Vendor","eventId":3}}
              ]
            }
            """);
            List<string> messages = [];
            var workflow = AppSettings.Load<Workflow>(dir, []).Profile;
            workflow.BindCheckers(AppContext.BaseDirectory, messages.Add);
            Check(messages.Count == 1 && workflow.Tasks[0].Manual && workflow.Tasks[1].CheckerType != null,
                "Missing checker, external checker or legacy WWID setting");
            var fields = MachineEvent.ReadFields("""<Event xmlns="urn:test"><EventData><Data Name="Result">PASS</Data></EventData></Event>""");
            var signature = new EventSignature("test", "Vendor", 3, new() { ["Result"] = "PASS" });
            Check(!signature.Matches(Event(3, 1)) && signature.Matches(Event(3, 1) with { Fields = fields }), "XML match");

            var clock = new Clock();
            Check(workflow.WwidAutofillMinutes == 2, "Load custom interval from JSON");
            var queueLog = new DailyLogger(Path.Combine(dir, "queue"), "Test", clock);
            using var queue = new IncidentQueue([workflow], clock, () => { }, queueLog);
            queue.Receive(Event(1, 1));
            queue.MarkShown(queue.Current!);
            queue.Receive(Event(1, 2));
            queue.Receive(Event(1, 3, "B"));
            var second = queue.Incidents.Last();
            Check(queue.Incidents.Count == 2 && queue.Current!.Occurrences == 2, "Deduplication");
            queue.Receive(Event(3, 4, "B"));
            queue.Receive(Event(2, 5, "B"));
            queue.Receive(Event(3, 6, "B"));
            Wait(() => second.Tasks[1].IsComplete);
            Check(!queue.Current!.Tasks[1].IsComplete && !queue.CanConfirm("12348428"), "Queued recovery correlation");
            queue.ConfirmAsync("19570831").GetAwaiter().GetResult();
            queue.MarkShown(second);
            Check(queue.Current == second && queue.AutofillWwid == "", "Debug skips only head, no autofill");
            Check(!queue.CanConfirm("12348428"), "Manual task required");
            second.Tasks[0].CheckedByOperator = true;
            foreach (string invalid in new[] { "", "1234567", "195708310", "abcd1234", "１２３４５６７８", "19570831 " })
                Check(!queue.CanConfirm(invalid), "Invalid WWID accepted");

            using var writeLock = File.Open(queueLog.GetLogFilePath(clock.UtcNow), FileMode.Open, FileAccess.Read, FileShare.None);
            var save = queue.ConfirmAsync("00123456");
            queue.Receive(Event(1, 7, "B"));
            Check(queue.Incidents.Count == 2 && !queue.CanConfirm("19570831"), "Repeat during save");
            writeLock.Dispose();
            Wait(() => save.IsCompleted);
            save.GetAwaiter().GetResult();
            clock.Seconds = 119;
            Check(queue.AutofillWwid == "00123456", "Autofill before configured expiry");
            clock.Seconds = 120;
            Check(queue.AutofillWwid == "", "Autofill at configured expiry");

            var broken = workflow.Tasks[1] with { Completion = null };
            using var unavailable = new IncidentQueue([workflow with { Tasks = [broken] }], clock, () => { }, queueLog);
            unavailable.Receive(Event(1, 1));
            Wait(() => unavailable.Current!.Tasks[0].Error != null);
            Check(!unavailable.CanConfirm("12348428") && unavailable.CanConfirm("19570831"), "Checker failure");
            var badFile = workflow.Tasks[0] with { Checker = "bad.dll" };
            File.WriteAllText(Path.Combine(dir, "bad.dll"), "broken");
            CheckerLoader.Bind(badFile, dir, messages.Add);
            Check(badFile.LoadError != null && !badFile.Manual, "Invalid DLL cannot become manual");
            CheckLogFile(dir);
            CheckDailyLoggerAndKiller(dir);
            CheckPopupRecovery(dir);

            using var dispatcher = new Control();
            _ = dispatcher.Handle;
            Exception? formError = null;
            dispatcher.BeginInvoke(() =>
            {
                try { CheckForm(workflow with { Tasks = [workflow.Tasks[0]] }, dir); }
                catch (Exception ex) { formError = ex; }
                finally { Application.ExitThread(); }
            });
            Application.Run();
            if (formError is not null) throw new Exception("UI checks failed", formError);
            Console.WriteLine($"{_checks} checks passed.");
        }
        finally { Directory.Delete(dir, recursive: true); }
    }

    private static void CheckLogFile(string dir)
    {
        string logs = Directory.CreateDirectory(Path.Combine(dir, "logs")).FullName;
        string config = Directory.CreateDirectory(Path.Combine(dir, "machines", "feeder")).FullName;
        string machine = Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "machines",
            "special-material-manager", "feeder-loaded.json");
        File.WriteAllText(Path.Combine(config, "feeder.json"), File.ReadAllText(machine)
            .Replace(@"\\\\172.21.206.144\\d$\\MachineControl\\Winnt\\Data\\Logfile", logs.Replace(@"\", @"\\")));
        List<string> messages = [];
        var workflow = AppSettings.Load<Workflow>(config, []).Profile;
        workflow.BindCheckers(dir, messages.Add);
        Check(messages.Count == 0 && ReminderText.Plain(workflow.Tasks.Single().Instruction) == "Please Teach the Feeder after slot in" &&
            workflow.Tasks.Single().Manual, "Machine profile loads beside EXE");

        const string line = "2026-12-04 08:40:16 - V2.34 Set event 'Feeder Loaded (1011)' for feeder number 24";
        static byte[] Bytes(string text) => System.Text.Encoding.ASCII.GetBytes(text);
        string older = Path.Combine(logs, "SpecialMaterialManagerAUTOLOG_20261204085843.LOG");
        string latest = Path.Combine(logs, "SpecialMaterialManagerAUTOLOG_20261204090000.LOG");
        File.WriteAllText(Path.Combine(logs, "SpecialMaterialManagerAUTOLOG_bad.LOG"), line + "\n");
        File.WriteAllText(older, line + "\n");
        File.SetLastWriteTimeUtc(older, DateTime.UtcNow.AddHours(1));
        var found = new List<MachineEvent>();
        var reader = new LatestLogReader(workflow);
        using (var writer = new FileStream(latest, FileMode.Create, FileAccess.Write, FileShare.Read))
        {
            writer.Write(Bytes(line + "\n"));
            writer.Flush();
            reader.Poll(found.Add);
            Check(reader.CurrentPath == latest && found.Count == 0, "Newest name, existing lines skipped");
            writer.Write(Bytes(line[..20]));
            writer.Flush();
            reader.Poll(found.Add);
            writer.Write(Bytes(line[20..] + "\r\nOther\n"));
            writer.Flush();
            reader.Poll(found.Add);
        }
        using var queue = new IncidentQueue([workflow], new Clock(), () => { }, new DailyLogger(dir, "Test"));
        Check(found.Count == 1 && found[0].Fields["Line"] == line && queue.Receive(found[0]), "Shared live append triggers");

        // Exclusive writer access may temporarily deny the poll; the reader retries without holding a handle.
        using (var writerLock = new FileStream(latest, FileMode.Append, FileAccess.Write, FileShare.None))
        {
            writerLock.Write(Bytes(line + " exclusive write\n"));
            writerLock.Flush();
            bool locked = false;
            try { reader.Poll(found.Add); }
            catch (IOException) { locked = true; }
            Check(locked && reader.CurrentPath == latest && found.Count == 1, "Exclusive write is retried without skipping");
        }
        reader.Poll(found.Add);
        Check(found.Count == 2, "Reader resumes at the previous position after a lock");

        string next = Path.Combine(logs, "SpecialMaterialManagerAUTOLOG_20261204100000.LOG");
        File.WriteAllText(next, line + "\n");
        reader.Poll(found.Add);
        Check(reader.CurrentPath == next && found.Count == 3 && found[2].Fields["Path"] == next,
            "Rotation ignores obsolete logs and reads the new log from its start");

        // Generic pattern: static file and lastWrite selection without any timestamp naming.
        string genericLogs = Directory.CreateDirectory(Path.Combine(dir, "generic-logs")).FullName;
        string logA = Path.Combine(genericLogs, "tool_z.err");
        string logB = Path.Combine(genericLogs, "tool_a.err");
        File.WriteAllText(logA, "FAULT\n");
        File.SetLastWriteTimeUtc(logA, DateTime.UtcNow.AddMinutes(-5));
        File.WriteAllText(logB, "FAULT\n");
        var genericWorkflow = new Workflow("Generic", null, null, null,
            [new TaskDefinition("t1", "Act", null, null, null)],
            new LogFileDefinition(genericLogs, "*.err", "FAULT", SelectLatestBy: "lastWrite", ReadExisting: true));
        var genericFound = new List<MachineEvent>();
        var genericReader = new LatestLogReader(genericWorkflow);
        genericReader.Poll(genericFound.Add);
        Check(genericReader.CurrentPath == logB && genericFound.Count == 1,
            "Generic wildcard and lastWrite selection work for arbitrary filenames");

        // Screen printer machine profile: heading/subHeading + EVENT.DAT trigger line.
        string spLogs = Directory.CreateDirectory(Path.Combine(dir, "sp-logs")).FullName;
        string spConfig = Directory.CreateDirectory(Path.Combine(dir, "sp-machines", "screen-printer")).FullName;
        string spMachine = Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "machines",
            "screen-printer", "DEK_Squeegee_Removal_Reminder.json");
        File.WriteAllText(Path.Combine(spConfig, "DEK_Squeegee_Removal_Reminder.json"), File.ReadAllText(spMachine)
            .Replace(@"E:\\Config", spLogs.Replace(@"\", @"\\")));
        List<string> spMessages = [];
        var spWorkflow = AppSettings.Load<Workflow>(spConfig, []).Profile;
        spWorkflow.BindCheckers(dir, spMessages.Add);
        Check(spMessages.Count == 0 &&
            spWorkflow.Title == "Remove the Squeegee." &&
            spWorkflow.TitleFontSize == 36 && spWorkflow.EffectiveTitleFontSize == 36 &&
            spWorkflow.Tasks.Single().Instruction == "Remove Squeegee before taking stencil out to avoid material drop onto tooling.",
            "Screen printer profile loads configurable title, titleFontSize, and instruction");
        string eventDat = Path.Combine(spLogs, "EVENT.DAT");
        File.WriteAllText(eventDat, "20/10/2026 19:00:00 10000 Startup\n");
        var spFound = new List<MachineEvent>();
        var spReader = new LatestLogReader(spWorkflow);
        spReader.Poll(spFound.Add);
        File.AppendAllText(eventDat, "20/10/2026 19:10:27 31268 Screen unloaded \n");
        spReader.Poll(spFound.Add);
        Check(spFound.Count == 1 && spFound[0].Fields["Line"] == "20/10/2026 19:10:27 31268 Screen unloaded " &&
            spFound[0].Fields["Path"] == eventDat,
            "Screen unloaded target line triggers reminder");
        File.AppendAllText(eventDat, "20/10/2026 19:12:00 Screen Unloaded\n");
        spReader.Poll(spFound.Add);
        Check(spFound.Count == 2 && spFound[1].Fields["Line"] == "20/10/2026 19:12:00 Screen Unloaded",
            "Log file contains matching is case-insensitive and matches without numeric prefix");
    }
    private static void CheckForm(Workflow workflow, string dir)
    {
        // 1) Single manual task: no checkbox, no click required, big task font, stacked alerts behind front window.
        var singleClock = new Clock();
        using (var singleQueue = new IncidentQueue([workflow], singleClock, () => { },
            new DailyLogger(dir, "UI", singleClock)))
        {
            var singlePath = Path.Combine(dir, "oneclick-reminder-2026-12-11.log");
            using var form = new ReminderForm(singleQueue);
            void Refresh() => form.UpdateQueue(new HashSet<string>());
            form.QueueChanged += Refresh;
            singleQueue.Receive(Event(1, 1));
            Refresh();
            T Find<T>(string id) where T : Control => (T)form.Controls.Find(id, true).Single();
            var banner = Find<Label>("Attention");
            var warnLeft = Find<ReminderForm.WarningTriangleIcon>("WarningIconLeft");
            var warnRight = Find<ReminderForm.WarningTriangleIcon>("WarningIconRight");
            var screen = Screen.FromControl(form).Bounds;
            Check(form.TopMost && !form.MinimizeBox && !form.ShowInTaskbar &&
                form.Width == screen.Width * 3 / 4 && form.Height == screen.Height * 3 / 4 &&
                Math.Abs((form.Left - screen.Left) - (screen.Right - form.Right)) <= 1 &&
                Math.Abs((form.Top - screen.Top) - (screen.Bottom - form.Bottom)) <= 1,
                "Reminder is centered at three quarters of each screen dimension");
            Check(banner.TextAlign == ContentAlignment.MiddleCenter &&
                warnLeft.Visible && warnRight.Visible &&
                warnLeft.Right <= banner.Left && banner.Right <= warnRight.Left,
                "Centered banner with flanking warning icons");
            Check(form.Controls.Find("ErrorList", true).Length == 0, "No left pending reminders panel");
            if (!SystemInformation.HighContrast)
            {
                Wait(() => warnLeft.TriangleColor == ReminderForm.WarningWhite && warnRight.TriangleColor == ReminderForm.WarningAmber);
                Wait(() => warnLeft.TriangleColor == ReminderForm.WarningAmber && warnRight.TriangleColor == ReminderForm.WarningWhite);
            }
            var title = Find<RichTextBox>("Title");
            var metadata = Find<Label>("Metadata");
            Check(title.Text == "Jam, \"A\"" &&
                title.Font.Size == workflow.EffectiveTitleFontSize &&
                form.Controls.Find("SubHeading", true).Length == 0 &&
                metadata.Text.Contains("Time"),
                "Title and metadata rendered with expected hierarchy and no subheading");
            form.Close();
            Check(form.Visible && singleQueue.Current != null, "Closing a pending reminder keeps it visible");
            var wwidLabel = Find<Label>("WwidLabel");
            var wwid = Find<TextBox>("Wwid");
            var confirm = Find<Button>("Confirm");
            var instructions = Find<Label>("Instructions");
            Check(instructions.Text == "Check the station & enter your eight-digit WWID to confirm." &&
                !instructions.UseMnemonic, "Custom JSON instruction displayed literally");
            var scroller = Find<Panel>("ContentScroller");
            Check(wwidLabel.Visible && wwidLabel.Font.Bold && wwidLabel.Right <= wwid.Left &&
                wwid.Visible && wwid.MaxLength == 8 && wwid.Right <= confirm.Left && !confirm.Enabled,
                "Footer label, max 8 digits, and layout");
            Check(instructions.Parent!.BackColor == form.BackColor &&
                instructions.TextAlign == ContentAlignment.MiddleCenter &&
                instructions.Font.Size > form.Font.Size, "Instructions centered on alert background with larger font");
            int originalWidth = form.Width;
            form.Width = 1600;
            int singleLineHeight = instructions.Height;
            form.Width = 720;
            var rootLayout = instructions.Parent!;
            Check(instructions.Height > singleLineHeight &&
                instructions.Right <= rootLayout.ClientSize.Width - rootLayout.Padding.Right &&
                scroller.Bottom <= instructions.Top,
                "Instructions wrap inside the alert layout without overlapping content");
            form.Width = 1600;
            Check(instructions.Height == singleLineHeight, "Instructions shrink back to one line when space permits");
            form.Width = originalWidth;
            wwid.Text = "19570831X";
            Check(!confirm.Enabled, "Invalid pasted code");

            var taskPanel = Find<TableLayoutPanel>("Tasks");
            var rows = taskPanel.Controls.OfType<ReminderForm.TaskRowPanel>().ToArray();
            Check(rows.Length == 1 && rows[0].Controls.OfType<CheckBox>().Count() == 0,
                "Single manual task has no checkbox");
            var caption = rows[0].Controls.OfType<RichTextBox>().Single();
            Check(form.Font.Name == "Arial" && form.Font.Size == 18 && banner.Font.Size == 36 &&
                caption.Font.Size > form.Font.Size * 1.5f, "JSON typography and enlarged task font");
            Check(caption.Text == "Inspect A\nthen B", "Formatted manual instruction");
            Check(caption.Right <= caption.Parent!.ClientSize.Width &&
                caption.GetPositionFromCharIndex(caption.TextLength - 1).Y + caption.Font.Height <= caption.ClientSize.Height,
                "Formatted task caption fits both lines");
            caption.Select(8, 1);
            Check(caption.SelectionFont is { Bold: true, Italic: true }, "Nested HTML emphasis");
            caption.Select(caption.TextLength - 1, 1);
            Check(caption.SelectionFont is { Bold: false, Underline: true }, "Underline after line break");

            // Entering WWID enables Confirm immediately for single manual task (no task click needed).
            wwid.Text = "00123456";
            Check(confirm.Enabled, "Single manual task does not require clicking task");

            // Second incident stacks behind the active window without stealing input.
            singleQueue.Receive(Event(1, 2, "B"));
            Refresh();
            Check(confirm.Enabled && wwid.Text == "00123456" && form.StackedWindows.Count == 1 &&
                form.StackedWindows[0].Visible && Find<Label>("QueueBadge").Visible,
                "Second incident appears behind existing window in sequence");

            // The window begins when the first confirmation succeeds.
            singleClock.Seconds = 400;
            using (File.Open(singlePath, FileMode.Open, FileAccess.Read, FileShare.None))
            {
                confirm.PerformClick();
                Wait(() => !form.IsSaving);
                Check(Find<Label>("SaveError").Visible && wwid.Text == "00123456" && confirm.Enabled,
                    "Retry after daily log lock");
            }
            confirm.PerformClick();
            Wait(() => !form.IsSaving);
            Check(singleQueue.Current?.Correlation == "B" && wwid.Text == "00123456" && confirm.Enabled &&
                form.StackedWindows.Count == 0, "FIFO, WWID auto-fill on subsequent alert, and stack shrinks");
            singleClock.Seconds = 520;
            Wait(() => wwid.Text == "");
            Check(!confirm.Enabled, "Open popup clears expired autofill");

            wwid.Text = "19570831";
            confirm.PerformClick();
            Wait(() => !form.IsSaving);
            Check(singleQueue.Current == null && !form.Visible, "Debug dismiss");
            var entries = File.ReadAllLines(singlePath);
            Check(entries.Length == 4 && entries[0].EndsWith("State=ON") &&
                entries[1].Contains("RESOLVED | WWID=00123456") && entries[1].EndsWith("State=OFF") &&
                entries[2].EndsWith("State=ON") && entries[3].Contains("DISMISSED | WWID=DEBUG") &&
                entries[3].EndsWith("State=OFF") && !entries[3].Contains("19570831"),
                "UI logs one pair per active popup, including log retry and debug dismissal");
            singleQueue.Receive(Event(1, 3));
            Refresh();
            Check(wwid.Text == "", "No autofill after debug");
            Check(entries[1].Contains("Error=" + System.Text.Json.JsonSerializer.Serialize("Jam, \"A\"")) &&
                entries[1].Contains("\"inspect\":\"manual\"") && entries[1].Contains("\"Correlation\":\"A\"") &&
                !Directory.EnumerateFiles(dir, "*.csv", SearchOption.AllDirectories).Any(),
                "Daily log alone contains the escaped title, task outcome and station");
            wwid.Text = "00000123";
            confirm.PerformClick();
            Wait(() => !form.IsSaving);
            singleQueue.Receive(Event(1, 4));
            Refresh();
            Check(wwid.Text == "00000123", "Autofill after hiding and reopening");
            wwid.Text = "00000456";
            singleClock.Seconds += 120;
            confirm.PerformClick();
            Wait(() => !form.IsSaving);
            Check(singleQueue.Current == null && File.ReadLines(singlePath).Last().Contains("00000456"),
                "Expiry preserves edits and saves the replacement operator");
        }

        // 2) Multi-task error: checkboxes visible, whole row-bar clickable, one-way green lock.
        var multiWorkflow = workflow with
        {
            Tasks =
            [
                workflow.Tasks[0],
                new TaskDefinition("step2",
                    "Verify the <b>latch</b> is fully closed before returning the tool to normal operation.",
                    null, null, null)
            ]
        };
        using var multiQueue = new IncidentQueue([multiWorkflow], new Clock(), () => { }, new DailyLogger(dir, "UI"));
        using var multiForm = new ReminderForm(multiQueue);
        void RefreshMulti() => multiForm.UpdateQueue(new HashSet<string>());
        multiForm.QueueChanged += RefreshMulti;
        multiQueue.Receive(Event(1, 10));
        RefreshMulti();
        T FindMulti<T>(string id) where T : Control => (T)multiForm.Controls.Find(id, true).Single();
        var multiWwid = FindMulti<TextBox>("Wwid");
        var multiConfirm = FindMulti<Button>("Confirm");
        multiWwid.Text = "00123456";
        Check(!multiConfirm.Enabled, "Multi-task requires completing all manual tasks");

        var multiRows = FindMulti<TableLayoutPanel>("Tasks").Controls.OfType<ReminderForm.TaskRowPanel>().ToArray();
        Check(multiRows.Length == 2, "Two task row bars rendered");
        var box0 = multiRows[0].Controls.OfType<CheckBox>().Single();
        var box1 = multiRows[1].Controls.OfType<CheckBox>().Single();
        var text0 = multiRows[0].Controls.OfType<RichTextBox>().Single();
        Check(box0.AccessibleName == text0.Text && !box0.Checked && !box1.Checked, "Checkboxes start unchecked");

        // Clicking the row-bar (not the checkbox) checks task 0 and turns the row green.
        typeof(Control).GetMethod("OnClick", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .Invoke(multiRows[0], [EventArgs.Empty]);
        Check(box0.Checked && multiRows[0].IsCompleted && !multiConfirm.Enabled, "Clicking row-bar completes task");
        if (!SystemInformation.HighContrast)
            Check(multiRows[0].BackColor == ReminderForm.CompletedGreen && text0.BackColor == ReminderForm.CompletedGreen,
                "Completed row-bar turns green");

        // One-way lock: attempting to uncheck or click again keeps it checked and green.
        box0.Checked = false;
        Check(box0.Checked && multiRows[0].IsCompleted, "Completed task cannot be unchecked");

        // Complete second task via instruction text click -> Confirm becomes enabled.
        var text1 = multiRows[1].Controls.OfType<RichTextBox>().Single();
        multiForm.Width = 720;
        var lastCharacter = text1.GetPositionFromCharIndex(text1.TextLength - 1);
        Check(lastCharacter.Y > text1.GetPositionFromCharIndex(0).Y &&
            lastCharacter.Y + text1.Font.Height <= text1.ClientSize.Height,
            "Formatted instructions wrap and grow within the checkbox row");
        typeof(Control).GetMethod("OnClick", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .Invoke(text1, [EventArgs.Empty]);
        Check(box1.Checked && multiRows[1].IsCompleted && multiConfirm.Enabled,
            "Completing all tasks enables Confirm");
    }

    private static void CheckPopupRecovery(string dir)
    {
        var clock = new Clock();
        var logger = new DailyLogger(Path.Combine(dir, "recovery"), AppIdentity.ProcessName, clock);
        var warnings = new List<string>();
        void Restart() => PopupLog.Start(logger, "Started (production, launch=scheduler).", warnings);
        var workflow = new Workflow("Station A", null, new EventSignature("Test", "Vendor", 9, null),
            null, [new TaskDefinition("inspect", "Inspect", null, null, null)]);
        Restart();
        using (var queue = new IncidentQueue([workflow], clock, () => { }, logger))
        {
            foreach (string id in new[] { "00123456", "19570831" })
            {
                queue.Receive(Event(9, 1));
                queue.MarkShown(queue.Current!);
                clock.UtcNow = clock.UtcNow.AddDays(1);
                queue.ConfirmAsync(id).GetAwaiter().GetResult();
            }
            queue.Receive(Event(9, 2));
            queue.MarkShown(queue.Current!);
        }
        Restart();
        string today = logger.GetLogFilePath(clock.UtcNow);
        Check(warnings.Count == 0 && !File.ReadAllText(today).Contains("UNRESOLVED"),
            "Normal confirmations, debug and orderly stops across midnight stay closed");

        var missing = Guid.NewGuid();
        logger.Info($"POPUP | Error=\"Station B\" | Incident={missing} | State=ON");
        logger.Info($"RESOLVED | WWID=12345678 | Error=\"Station B\" | Incident={Guid.NewGuid()} | State=OFF");
        logger.Info($"RESOLVED | WWID=00123456 | Error=\"Station B\" | Incident={missing} | State=O");
        clock.UtcNow = clock.UtcNow.AddDays(3);
        using (File.Open(today, FileMode.Open, FileAccess.Read, FileShare.None))
            Restart();
        Check(warnings.Count == 1, "Locked old log reports recovery failure");
        warnings.Clear();
        Restart();
        Restart();
        var lines = File.ReadAllLines(logger.GetLogFilePath(clock.UtcNow));
        var recovered = lines.Single(line => line.Contains("UNRESOLVED"));
        Check(warnings.Count == 0 && recovered.Contains("WWID=NONE") && recovered.Contains("StoppedAt=UNKNOWN") &&
            recovered.Contains("StartedAt=2026-12-13 08:00:00.000 +00:00") &&
            recovered.EndsWith($"Error=\"Station B\" | Incident={missing} | State=OFF"),
            "Unmatched popup reported once after offline days, with original start and no invented resolution");
        var legacy = Guid.NewGuid();
        logger.Info($"POPUP | Error=\"Previous version\" | Incident={legacy}");
        Restart();
        Restart();
        Check(File.ReadLines(logger.GetLogFilePath(clock.UtcNow)).Count(line =>
            line.Contains("UNRESOLVED") && line.Contains(legacy.ToString())) == 1,
            "A same-day popup from an earlier release is recovered just once");
    }

    private static void CheckDailyLoggerAndKiller(string dir)
    {
        string logDir = Path.Combine(dir, "daily-logs");
        var clock = new Clock { UtcNow = new DateTimeOffset(2026, 12, 11, 9, 15, 0, TimeSpan.Zero) };
        var appLog = new DailyLogger(logDir, AppIdentity.ProcessName, clock);
        appLog.Info("Started\nproduction");

        string day1File = Path.Combine(logDir, "oneclick-reminder-2026-12-11.log");
        Check(File.Exists(day1File), "Daily log file created for day 1");
        string[] day1Lines = File.ReadAllLines(day1File);
        Check(day1Lines.Length == 1 && day1Lines[0].Contains("[INFO] [OneClickReminder] Started production", StringComparison.Ordinal),
            "Daily log formats single-line entries");

        clock.UtcNow = new DateTimeOffset(2026, 12, 12, 0, 5, 0, TimeSpan.Zero);
        var killerLog = new DailyLogger(logDir, AppIdentity.KillerProcessName, clock);

        var none = ProcessKiller.KillAll(killerLog.Write, () => [], "tester@host");
        Check(none == new KillResult(0, 0, 0), "Killer reports zero when nothing is running");

        int disposed = 0;
        bool killed101 = false;
        var mixed = ProcessKiller.KillAll(
            killerLog.Write,
            () =>
            [
                new TargetProcess(101, () => killed101 = true, () => disposed++),
                new TargetProcess(202, () => throw new Win32Exception("Access denied"), () => disposed++)
            ],
            "tester@host");

        Check(mixed == new KillResult(2, 1, 1) && killed101 && disposed == 2,
            "Killer terminates matching targets, reports errors, and disposes handles");

        string day2File = Path.Combine(logDir, "oneclick-reminder-2026-12-12.log");
        Check(File.Exists(day2File) && File.ReadAllLines(day1File).Length == 1,
            "New daily log file is created on a new day without altering prior day");
        string day2Text = File.ReadAllText(day2File);
        Check(day2Text.Contains("[INFO] [KillOneClickReminder] Kill requested by tester@host; no OneClickReminder process running.", StringComparison.Ordinal),
            "No-process kill request logged");
        Check(day2Text.Contains("[WARN] [KillOneClickReminder] Killed OneClickReminder (PID 101) requested by tester@host.", StringComparison.Ordinal),
            "Kill event logged");
        Check(day2Text.Contains("[ERROR] [KillOneClickReminder] Failed to kill OneClickReminder (PID 202) requested by tester@host: Access denied", StringComparison.Ordinal),
            "Kill failure logged");

        // Verify POPUP and RESOLVED (WWID + timestamp + duration) single-line log entries.
        var wf = new Workflow("<b>Feeder</b> fault", null, new EventSignature("Test", "Vendor", 9, null),
            null, [new TaskDefinition("t1", "Teach feeder", null, null, null)]);
        var popupClock = new Clock { Seconds = 100, UtcNow = new DateTimeOffset(2026, 12, 13, 10, 0, 0, TimeSpan.Zero) };
        var incidentLog = new DailyLogger(logDir, AppIdentity.ProcessName, popupClock);
        using var logQueue = new IncidentQueue([wf], popupClock, () => { }, incidentLog);
        logQueue.Receive(new MachineEvent("Test", "Vendor", 9, 1, popupClock.UtcNow, new Dictionary<string, string>()));
        logQueue.MarkShown(logQueue.Current!);
        var incidentId = logQueue.Current!.Id;
        logQueue.MarkShown(logQueue.Current!);
        popupClock.Seconds = 175;
        popupClock.UtcNow = popupClock.UtcNow.AddSeconds(75);
        logQueue.ConfirmAsync("00123456").GetAwaiter().GetResult();

        string day3File = Path.Combine(logDir, "oneclick-reminder-2026-12-13.log");
        string[] day3Lines = File.ReadAllLines(day3File);
        Check(day3Lines.Length == 2, "Popup and resolution each write one line");
        Check(day3Lines[0].EndsWith($"Incident={incidentId} | State=ON") &&
            day3Lines[1].Contains($"Incident={incidentId} |") && day3Lines[1].EndsWith("State=OFF"), "Matching popup lifecycle IDs");
        Check(day3Lines[0].Contains("[2026-12-13 10:00:00.000 +00:00] [INFO] [OneClickReminder] POPUP | Error=\"Feeder fault\" | Incident=", StringComparison.Ordinal),
            "Popup line records timestamp and error");
        Check(day3Lines[1].Contains("[2026-12-13 10:01:15.000 +00:00] [INFO] [OneClickReminder] RESOLVED | WWID=00123456 | Duration=00:01:15 (75.0s) | Error=\"Feeder fault\" | Incident=", StringComparison.Ordinal),
            "Resolution line records timestamp, WWID, and resolve duration on one line");

        var fault = Event(9, 1);
        var clock2 = new Clock();
        using var reuse = new IncidentQueue([wf], clock2, () => { }, incidentLog);
        reuse.Receive(fault);
        void Submit(string id)
        {
            reuse.ConfirmAsync(id).GetAwaiter().GetResult();
            reuse.Receive(fault);
        }
        Submit("00001234");
        clock2.Seconds = 1799;
        Check(reuse.AutofillWwid == "00001234", "Default interval before expiry");
        Submit("00001234");
        clock2.Seconds = 1800;
        Check(reuse.AutofillWwid == "", "Repeated confirmation does not extend the interval");
        Submit("00001234");
        clock2.Seconds = 2000;
        Submit("00004321");
        clock2.Seconds = 3600;
        Check(reuse.AutofillWwid == "00004321", "Changed operator gets a fresh window");
        Submit("19570831");
        Check(reuse.AutofillWwid == "", "Debug clears the last operator");
        using var disabled = new IncidentQueue([wf with { WwidAutofillMinutes = 0 }], clock2, () => { }, incidentLog);
        disabled.Receive(fault);
        disabled.ConfirmAsync("00123456").GetAwaiter().GetResult();
        disabled.Receive(fault);
        Check(disabled.AutofillWwid == "", "Zero disables autofill");
        using var interrupted = new IncidentQueue([wf], popupClock, () => { }, incidentLog);
        interrupted.Receive(fault);
        interrupted.MarkShown(interrupted.Current!);
        interrupted.Dispose();
        var last = File.ReadLines(day3File).Last();
        Check(last.Contains("INTERRUPTED | WWID=NONE") && last.EndsWith("State=OFF"), "Unresolved exit has no operator");
        using var failed = new IncidentQueue([wf], popupClock, () => { }, incidentLog);
        failed.Receive(fault);
        using (File.Open(day3File, FileMode.Open, FileAccess.Read, FileShare.None))
            failed.MarkShown(failed.Current!);
        Check(failed.LogError?.Contains("ON") == true, "Log failure reported");
        popupClock.UtcNow = popupClock.UtcNow.AddDays(1);
        failed.ConfirmAsync("00123456").GetAwaiter().GetResult();
        Check(failed.LogError == null && File.ReadLines(day3File).Last().EndsWith("State=ON") &&
            File.ReadLines(incidentLog.GetLogFilePath(popupClock.UtcNow)).Single().EndsWith("State=OFF"),
            "Retry restores ON to its original day before writing OFF");
    }
}
