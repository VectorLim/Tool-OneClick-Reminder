namespace OneClickReminder;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
#if NET6_0_OR_GREATER
        ApplicationConfiguration.Initialize();
#else
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
#endif
        try { Run(args); }
        catch (InvalidDataException ex)
        {
            MessageBox.Show(ex.Message, AppIdentity.DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private static void Run(string[] args)
    {
        var (workflow, config, logs, demo, preview) = AppSettings.Load<Workflow>(AppContext.BaseDirectory, args);
        using var instance = new Mutex(true, $@"Local\{AppIdentity.ProcessName}{(demo ? ".Demo" : "")}", out bool firstInstance);
        if (!firstInstance)
            return;
        var messages = new List<string>();
        workflow.BindCheckers(Path.Combine(AppContext.BaseDirectory, "tasks"), messages.Add);

        var logger = new DailyLogger(logs, AppIdentity.ProcessName);
        string mode = demo ? "demo" : preview ? "preview" : "production";
        string launch = args.Contains("--scheduled") ? "scheduler" : "manual";
        PopupLog.Start(logger, $"Started ({mode}, launch={launch}, workflows=1, config={config}).", messages);
        foreach (string message in messages)
            logger.TryWrite("WARN", message, out _);

        using (var app = new ReminderApplication([workflow], messages,
            logger, preview, allowTrayExit: demo || preview))
            Application.Run(app);
        logger.TryWrite("INFO", $"Exited ({mode}).", out _);
    }
}

internal sealed class ReminderApplication : ApplicationContext
{
    private readonly Control _dispatcher = new();
    private readonly IncidentQueue _queue;
    private readonly ReminderForm _form;
    private readonly IEventSource[] _sources;
    private readonly NotifyIcon _tray;
    private readonly ContextMenuStrip _menu = new();
    private readonly IReadOnlyList<string> _configurationMessages;
    private volatile bool _stopping;
    private bool _logWarningShown;

    public ReminderApplication(IReadOnlyList<Workflow> workflows, IReadOnlyList<string> configurationMessages,
        DailyLogger logger, bool preview = false, bool allowTrayExit = false)
    {
        _configurationMessages = configurationMessages;
        _queue = new IncidentQueue(workflows, TimeProvider.System, () => Dispatch(Refresh), logger);
        _ = _dispatcher.Handle;
        _form = new ReminderForm(_queue);
        _form.QueueChanged += Refresh;
        void OpenOrShowStatus()
        {
            if (_queue.Current is null)
                ShowStatus();
            else
                _form.BringForward();
        }

        void OnEvent(MachineEvent occurrence)
        {
            if (_queue.Receive(occurrence))
                Refresh();
        }

        _menu.Items.Add("Open reminder", null, (_, _) => OpenOrShowStatus());
        _menu.Items.Add("Monitoring status", null, (_, _) => ShowStatus());
        if (allowTrayExit)
        {
            _menu.Items.Add("Exit", null, (_, _) =>
            {
                if (!_form.IsSaving)
                    ExitThread();
            });
        }
        _tray = new NotifyIcon { Icon = SystemIcons.Warning, ContextMenuStrip = _menu, Visible = true };
        _tray.DoubleClick += (_, _) => OpenOrShowStatus();

        _sources =
        [
            new WindowsEvents(workflows.SelectMany(workflow => workflow.Signatures()), Dispatch, OnEvent, Refresh),
            new LogFiles(workflows, Dispatch, OnEvent, Refresh)
        ];
        if (preview)
        {
            foreach (var workflow in workflows)
            {
                var trigger = workflow.Trigger;
                _queue.Receive(new MachineEvent(trigger?.Channel ?? workflow.LogChannel, trigger?.Provider ?? "Logfile",
                    trigger?.EventId ?? 0, 1, DateTimeOffset.UtcNow, trigger?.Fields ?? []));
            }
            Refresh();
        }
        else
        {
            foreach (var source in _sources)
                source.Start();
        }
        if (workflows.Count == 0 || configurationMessages.Count > 0 || _sources.Any(source => source.HasUnavailableSources))
            _tray.ShowBalloonTip(5000, "OneClick Reminder", "Open Monitoring status to check workflows and channels.", ToolTipIcon.Warning);
    }

    private void Dispatch(Action action)
    {
        if (_stopping)
            return;
        try
        {
            _dispatcher.BeginInvoke(() =>
            {
                if (!_stopping)
                    action();
            });
        }
        catch (InvalidOperationException) when (_stopping)
        {
            // A final callback can race with disposal of the window handle.
        }
    }

    private void Refresh()
    {
        var onlineChannels = _sources.SelectMany(source => source.OnlineChannels).ToHashSet(StringComparer.OrdinalIgnoreCase);
        _form.UpdateQueue(onlineChannels);
        int pending = _queue.Incidents.Count;
        if (!_logWarningShown && _queue.LogError is { } error)
        {
            _logWarningShown = true;
            _tray.ShowBalloonTip(5000, AppIdentity.DisplayName, error, ToolTipIcon.Warning);
        }
        string status = _queue.LogError is not null || _configurationMessages.Count > 0 || _sources.Any(source => source.HasUnavailableSources) ||
            onlineChannels.Count == 0
            ? "check monitoring status" : "monitoring";
        _tray.Text = pending > 0 ? $"OneClick Reminder — {pending} pending, {status}" : $"OneClick Reminder — {status}";
    }

    private void ShowStatus()
    {
        var status = string.Join(Environment.NewLine, _sources.Select(source => source.Status)
            .Where(text => text.Length > 0).Concat(_configurationMessages).DefaultIfEmpty("No reminders configured."));
        if (_queue.LogError is { } error)
            status += Environment.NewLine + error;
        MessageBox.Show(status, "OneClick Reminder", MessageBoxButtons.OK, MessageBoxIcon.Information);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _stopping = true;
            foreach (var source in _sources)
                source.Dispose();
            _queue.Dispose();
            _tray.Dispose();
            _menu.Dispose();
            _form.Dispose();
            _dispatcher.Dispose();
        }
        base.Dispose(disposing);
    }
}
