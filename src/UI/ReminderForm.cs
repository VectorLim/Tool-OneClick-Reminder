using System.ComponentModel;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.Runtime.InteropServices;

namespace OneClickReminder;

internal abstract class AlertFormBase : Form
{
    private const int WmSysCommand = 0x0112;
    private const int ScMinimize = 0xF020;

    protected virtual bool AllowUserClose => false;

    protected AlertFormBase(Color alertBackground)
    {
        Text = AppIdentity.DisplayName;
        ShowIcon = false;
        AutoScaleMode = AutoScaleMode.Dpi;
        FormBorderStyle = FormBorderStyle.None;
        MinimizeBox = MaximizeBox = ControlBox = false;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        TopMost = true;
        BackColor = SystemInformation.HighContrast ? SystemColors.Window : alertBackground;
        ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : Color.White;
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (!AllowUserClose && e.CloseReason == CloseReason.UserClosing)
            e.Cancel = true;
        base.OnFormClosing(e);
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == WmSysCommand && (m.WParam.ToInt64() & 0xFFF0) == ScMinimize)
            return;
        base.WndProc(ref m);
    }
}

internal sealed class ReminderForm : AlertFormBase
{
    private const int CascadeStepPx = 22;
    private const int MaxCascadeSteps = 4;
    private const uint SwpNoSize = 0x0001;
    private const uint SwpNoMove = 0x0002;
    private const uint SwpNoActivate = 0x0010;

    internal static readonly Color AlertRed = Color.FromArgb(154, 28, 42);
    internal static readonly Color WarningAmber = Color.FromArgb(255, 213, 79);
    internal static readonly Color WarningWhite = Color.White;
    private static readonly Color TitleYellow = Color.FromArgb(255, 235, 59);
    private static readonly Color AccentGold = Color.FromArgb(255, 232, 163);
    private static readonly Color MetadataText = Color.FromArgb(238, 232, 232);
    private static readonly Color TaskRowBack = Color.FromArgb(120, 20, 32);
    private static readonly Color TaskRowBorder = Color.FromArgb(215, 130, 140);
    internal static readonly Color CompletedGreen = Color.FromArgb(198, 239, 206);
    private static readonly Color CompletedBorderGreen = Color.FromArgb(46, 125, 50);
    private static readonly Color ConfirmBlue = Color.FromArgb(52, 108, 176);
    private static readonly Color ConfirmBlueBorder = Color.FromArgb(155, 198, 245);
    private static readonly Color ConfirmDisabledBack = Color.FromArgb(118, 48, 58);
    private static readonly Color ConfirmDisabledFore = Color.FromArgb(205, 165, 170);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int x, int y, int cx, int cy, uint uFlags);

    private readonly System.Windows.Forms.Timer _bannerTimer = new() { Interval = 650 };
    private readonly System.Windows.Forms.Timer _autofillTimer = new() { Interval = 1000 };
    private bool _warningPhase;
    private readonly WarningTriangleIcon _warningLeft = new()
    {
        Name = "WarningIconLeft", Anchor = AnchorStyles.Right, Margin = new Padding(0, 0, 14, 0)
    };
    private readonly WarningTriangleIcon _warningRight = new()
    {
        Name = "WarningIconRight", Anchor = AnchorStyles.Left, Margin = new Padding(14, 0, 0, 0)
    };
    private readonly Label _banner = new()
    {
        Name = "Attention", Text = "ATTENTION", AutoSize = true, Anchor = AnchorStyles.None,
        TextAlign = ContentAlignment.MiddleCenter, Margin = Padding.Empty, Padding = new Padding(4, 4, 4, 4)
    };
    private readonly Label _annotation = new()
    {
        Name = "Instructions", UseMnemonic = false, AutoSize = true, Dock = DockStyle.Fill,
        TextAlign = ContentAlignment.MiddleCenter, Margin = new Padding(0, 12, 0, 4)
    };
    private readonly Label _queueBadge = new()
    {
        Name = "QueueBadge", AutoSize = true, Dock = DockStyle.Fill, Visible = false,
        TextAlign = ContentAlignment.MiddleRight, Margin = new Padding(0, 0, 2, 4)
    };

    private readonly IncidentQueue _queue;
    private Font? _bodyFont;
    private Font? _headerFont;
    private Font? _titleFont;
    private Font? _metadataFont;
    private Font? _instructionFont;
    private Font? _taskFont;
    private Font? _inputFont;
    private Font? _confirmFont;

    private readonly TableLayoutPanel _tasks = new()
    {
        Name = "Tasks", Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
        ColumnCount = 1, Padding = new Padding(24, 4, 24, 4)
    };
    private readonly TableLayoutPanel _footer = new()
    {
        Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 5
    };
    private readonly Label _wwidLabel = new()
    {
        Name = "WwidLabel", Text = "Enter your WWID:", AutoSize = true,
        Anchor = AnchorStyles.Right, Margin = new Padding(0, 0, 12, 0)
    };
    private const string WwidPlaceholder = "8-digit WWID";
    private readonly TextBox _wwid = new()
    {
        Name = "Wwid",
#if NET5_0_OR_GREATER
        PlaceholderText = WwidPlaceholder,
#endif
        AccessibleName = "WWID", MaxLength = 8, Width = 220,
        Anchor = AnchorStyles.None, Margin = new Padding(0, 0, 16, 0)
    };
    private readonly Button _confirm = new()
    {
        Name = "Confirm", Text = "Confirm", AutoSize = true, MinimumSize = new Size(160, 48),
        Padding = new Padding(22, 8, 22, 8), Anchor = AnchorStyles.Left, Margin = Padding.Empty
    };
    private readonly Label _saveError = new()
    {
        Name = "SaveError", AutoSize = true, Dock = DockStyle.Fill,
        TextAlign = ContentAlignment.MiddleCenter, Visible = false
    };
    private readonly List<(IncidentTask Task, Label Status, TaskRowPanel Row)> _statusLabels = [];
    private readonly List<StackedAlertForm> _stackedWindows = [];
    private Incident? _shown;
    private int _pendingCount;

    public event Action? QueueChanged;
    public bool IsSaving { get; private set; }
    internal IReadOnlyList<Form> StackedWindows => _stackedWindows;

    public ReminderForm(IncidentQueue queue) : base(AlertRed)
    {
        _queue = queue;

        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, Padding = new Padding(32, 20, 32, 24), ColumnCount = 1, RowCount = 6,
            BackColor = BackColor, ForeColor = ForeColor
        };
        root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));

        var attentionBanner = new TableLayoutPanel
        {
            Name = "AttentionBanner", Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = 5, Margin = new Padding(0, 0, 0, 4), BackColor = BackColor
        };
        attentionBanner.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        attentionBanner.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        attentionBanner.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        attentionBanner.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        attentionBanner.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        attentionBanner.Controls.Add(_warningLeft, 1, 0);
        attentionBanner.Controls.Add(_banner, 2, 0);
        attentionBanner.Controls.Add(_warningRight, 3, 0);

        _bannerTimer.Tick += (_, _) =>
        {
            _warningPhase = !_warningPhase;
            ApplyWarningColors();
        };
        VisibleChanged += (_, _) =>
        {
            _warningPhase = false;
            ApplyWarningColors();
            _bannerTimer.Enabled = Visible && !SystemInformation.HighContrast;
        };
        ApplyWarningColors();

        root.Controls.Add(attentionBanner, 0, 0);
        root.Controls.Add(_queueBadge, 0, 1);

        _tasks.BackColor = BackColor;
        _tasks.ForeColor = ForeColor;
        _tasks.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        WrapLabels(_tasks);
        var scroller = new Panel
        {
            Name = "ContentScroller", Dock = DockStyle.Fill, AutoScroll = true,
            Margin = Padding.Empty, BackColor = BackColor
        };
        scroller.Controls.Add(_tasks);
        root.Controls.Add(scroller, 0, 2);

        _annotation.ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : AccentGold;
        root.Controls.Add(_annotation, 0, 3);

        _saveError.ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : WarningAmber;
        _saveError.Margin = new Padding(0, 6, 0, 0);
        root.Controls.Add(_saveError, 0, 4);

        if (!SystemInformation.HighContrast)
        {
            _confirm.FlatStyle = FlatStyle.Flat;
            _confirm.FlatAppearance.BorderSize = 2;
        }
        _footer.Margin = new Padding(0, 14, 0, 0);
        _footer.BackColor = BackColor;
        _footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        _footer.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _footer.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _footer.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        _footer.Controls.Add(_wwidLabel, 1, 0);
        _footer.Controls.Add(_wwid, 2, 0);
        _footer.Controls.Add(_confirm, 3, 0);
        root.Controls.Add(_footer, 0, 5);
        WrapLabels(root);
        Controls.Add(root);

        AcceptButton = _confirm;
        _wwid.KeyPress += (_, e) =>
        {
            if (!char.IsControl(e.KeyChar) && e.KeyChar is not (>= '0' and <= '9'))
                e.Handled = true;
        };
        _autofillTimer.Tick += (_, _) => ClearExpiredAutofill();
        _wwid.TextChanged += (_, _) =>
        {
            _autofillTimer.Stop();
            // Reject invalid pasted values whole. Truncation could turn a different ID into a valid one.
            if (_wwid.Text.Any(c => c is not (>= '0' and <= '9')))
                _wwid.Clear();
            UpdateConfirm();
        };
        _confirm.Click += async (_, _) => await ConfirmAsync();
    }

    private void ApplyWarningColors()
    {
        if (SystemInformation.HighContrast)
        {
            _banner.BackColor = SystemColors.Window;
            _banner.ForeColor = SystemColors.WindowText;
            _warningLeft.BackColor = _warningRight.BackColor = SystemColors.Window;
            _warningLeft.TriangleColor = _warningRight.TriangleColor = SystemColors.WindowText;
            _warningLeft.MarkColor = _warningRight.MarkColor = SystemColors.Window;
            return;
        }

        _banner.BackColor = AlertRed;
        _banner.ForeColor = Color.White;
        _warningLeft.BackColor = _warningRight.BackColor = AlertRed;
        _warningLeft.MarkColor = _warningRight.MarkColor = AlertRed;
        _warningLeft.TriangleColor = _warningPhase ? WarningWhite : WarningAmber;
        _warningRight.TriangleColor = _warningPhase ? WarningAmber : WarningWhite;
    }

    public void UpdateQueue(ISet<string> onlineChannels)
    {
        bool added = _queue.Incidents.Count > _pendingCount;
        _pendingCount = _queue.Incidents.Count;
        var incident = _queue.Current;
        if (incident is null)
        {
            _shown = null;
            _wwid.Clear();
            ClearStackedWindows();
            Hide();
            return;
        }

        bool advanced = !ReferenceEquals(incident, _shown);
        if (advanced)
        {
            _shown = incident;
            BuildChecklist(incident, _queue.AutofillWwid);
        }

        _queueBadge.Visible = _queue.Incidents.Count > 1;
        if (_queueBadge.Visible)
            _queueBadge.Text = $"Alert 1 of {_queue.Incidents.Count}";

        foreach (var (task, label, row) in _statusLabels)
        {
            label.Text = task.IsComplete ? "Verified" : task.IsAvailable(onlineChannels)
                ? "Waiting for verification" : "Verification unavailable" + (task.Error is null ? "" : $" — {task.Error}");
            if (task.IsComplete && !row.IsCompleted)
                row.SetCompleted();
        }
        UpdateConfirm();

        if (advanced || (added && (!Visible || WindowState == FormWindowState.Minimized)))
        {
            BringForward();
            if (advanced)
            {
                _queue.MarkShown(incident);
                _wwid.Focus();
                _wwid.SelectAll();
            }
        }
        SyncStackedWindows();
    }

    public void BringForward()
    {
        if (!Visible)
        {
            var screen = Screen.FromPoint(Cursor.Position).Bounds;
            var size = new Size(screen.Width * 3 / 4, screen.Height * 3 / 4);
            Bounds = new Rectangle(screen.Left + (screen.Width - size.Width) / 2,
                screen.Top + (screen.Height - size.Height) / 2, size.Width, size.Height);
            Show();
        }
        Activate();
        OrderStackedWindows();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _bannerTimer.Dispose();
            _autofillTimer.Dispose();
            ClearStackedWindows();
        }
        base.Dispose(disposing);
        if (disposing)
            DisposeFonts();
    }

    private void DisposeFonts()
    {
        _bodyFont?.Dispose();
        _headerFont?.Dispose();
        _titleFont?.Dispose();
        _metadataFont?.Dispose();
        _instructionFont?.Dispose();
        _taskFont?.Dispose();
        _inputFont?.Dispose();
        _confirmFont?.Dispose();
    }

    private void SyncStackedWindows()
    {
        int needed = Math.Max(0, _queue.Incidents.Count - 1);
        while (_stackedWindows.Count > needed)
        {
            var last = _stackedWindows[^1];
            _stackedWindows.RemoveAt(_stackedWindows.Count - 1);
            last.ForceClose();
        }
        while (_stackedWindows.Count < needed)
            _stackedWindows.Add(new StackedAlertForm(BringForward));

        if (needed == 0 || !Visible)
            return;

        var screen = Screen.FromControl(this).Bounds;
        for (int i = 0; i < needed; i++)
        {
            var bg = _stackedWindows[i];
            int step = Math.Min(i + 1, MaxCascadeSteps);
            int left = Math.Min(Left + step * CascadeStepPx, screen.Right - Width - 4);
            int top = Math.Min(Top + step * CascadeStepPx, screen.Bottom - Height - 4);
            bg.Bounds = new Rectangle(Math.Max(screen.Left + 4, left), Math.Max(screen.Top + 4, top), Width, Height);
            bg.ShowIncident(_queue.Incidents[i + 1], i + 2, _queue.Incidents.Count);
            if (!bg.Visible)
                bg.Show();
        }
        OrderStackedWindows();
    }

    private void OrderStackedWindows()
    {
        if (!Visible || !IsHandleCreated)
            return;
        IntPtr prev = Handle;
        foreach (var bg in _stackedWindows)
        {
            if (bg.Visible && bg.IsHandleCreated)
            {
                SetWindowPos(bg.Handle, prev, 0, 0, 0, 0, SwpNoMove | SwpNoSize | SwpNoActivate);
                prev = bg.Handle;
            }
        }
    }

    private void ClearStackedWindows()
    {
        foreach (var bg in _stackedWindows)
            bg.ForceClose();
        _stackedWindows.Clear();
    }

    private void BuildChecklist(Incident incident, string prefill)
    {
        var workflow = incident.Workflow;
        if (_bodyFont == null || _bodyFont.OriginalFontName != workflow.FontFamily || _bodyFont.Size != workflow.FontSize ||
            _titleFont?.Size != workflow.EffectiveTitleFontSize)
        {
            var oldBody = _bodyFont;
            var oldHeader = _headerFont;
            var oldTitle = _titleFont;
            var oldMetadata = _metadataFont;
            var oldInstruction = _instructionFont;
            var oldTask = _taskFont;
            var oldInput = _inputFont;
            var oldConfirm = _confirmFont;

            Font = _bodyFont = new Font(workflow.FontFamily, workflow.FontSize);
            _headerFont = new Font(Font.FontFamily, Font.Size * 2f, FontStyle.Bold);
            _titleFont = new Font(Font.FontFamily, workflow.EffectiveTitleFontSize, FontStyle.Bold);
            _metadataFont = new Font("Consolas", Math.Max(12f, Font.Size * 1.15f), FontStyle.Regular);
            _instructionFont = new Font(Font.FontFamily, Font.Size * 1.35f, FontStyle.Bold);
            _taskFont = new Font(Font.FontFamily, Font.Size * 1.6f);
            _inputFont = new Font(Font.FontFamily, Font.Size * 1.15f);
            _confirmFont = new Font(Font.FontFamily, Font.Size * 1.15f, FontStyle.Bold);

            _banner.Font = _headerFont;
            int iconSize = Math.Max(34, Math.Min(68, (int)(_headerFont.Height * 0.85)));
            _warningLeft.Size = new Size(iconSize, iconSize);
            _warningRight.Size = new Size(iconSize, iconSize);
            _annotation.Font = _instructionFont;
            _queueBadge.Font = _confirmFont;
            _wwidLabel.Font = _confirmFont;
            _wwid.Font = _inputFont;
            _confirm.Font = _confirmFont;
            _wwid.Width = Math.Max(200, TextRenderer.MeasureText(WwidPlaceholder + "    ", _inputFont).Width);
            _confirm.MinimumSize = new Size(Math.Max(160, TextRenderer.MeasureText("  Confirm  ", _confirmFont).Width),
                Math.Max(48, _inputFont.Height + 18));

            oldBody?.Dispose();
            oldHeader?.Dispose();
            oldTitle?.Dispose();
            oldMetadata?.Dispose();
            oldInstruction?.Dispose();
            oldTask?.Dispose();
            oldInput?.Dispose();
            oldConfirm?.Dispose();
        }
        _saveError.Visible = false;
        _annotation.Text = workflow.WwidInstruction;
        _wwid.Text = prefill;
        _autofillTimer.Enabled = prefill.Length > 0;

        _tasks.SuspendLayout();
        while (_tasks.Controls.Count > 0)
            _tasks.Controls[0].Dispose();
        _tasks.RowStyles.Clear();
        _tasks.RowCount = 0;
        _statusLabels.Clear();

        Color titleColor = SystemInformation.HighContrast ? SystemColors.WindowText : TitleYellow;
        Color accentColor = SystemInformation.HighContrast ? SystemColors.WindowText : AccentGold;
        Color metaColor = SystemInformation.HighContrast ? SystemColors.WindowText : MetadataText;

        var titleView = FormattedText(workflow.Title, _titleFont!, FontStyle.Bold, BackColor, titleColor, centered: true);
        titleView.Name = "Title";
        titleView.Margin = new Padding(0, 6, 0, 12);
        AddRow(titleView);

        if (!string.IsNullOrWhiteSpace(workflow.Details))
        {
            var detailsView = FormattedText(workflow.Details!, Font, FontStyle.Regular, BackColor, accentColor, centered: true);
            detailsView.Name = "Details";
            detailsView.Margin = new Padding(0, 0, 0, 12);
            AddRow(detailsView);
        }

        var facts = BuildMetadataLines(incident);
        var metaHolder = new TableLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top,
            ColumnCount = 3, BackColor = BackColor, Margin = new Padding(0, 4, 0, 18)
        };
        metaHolder.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        metaHolder.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        metaHolder.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        metaHolder.Controls.Add(new Label
        {
            Name = "Metadata",
            Text = string.Join(Environment.NewLine, facts),
            Font = _metadataFont,
            AutoSize = true, UseMnemonic = false,
            TextAlign = ContentAlignment.MiddleLeft,
            BackColor = BackColor,
            ForeColor = metaColor,
            Margin = Padding.Empty
        }, 1, 0);
        AddRow(metaHolder);

        bool singleManualTask = incident.Tasks.Length == 1 && incident.Tasks[0].Definition.Manual;
        Color taskTextColor = SystemInformation.HighContrast ? SystemColors.WindowText : Color.White;
        foreach (var task in incident.Tasks)
        {
            if (singleManualTask)
            {
                var row = new TaskRowPanel(showCheckbox: false, clickable: false);
                var instruction = FormattedText(task.Definition.Instruction, _taskFont!, FontStyle.Regular, row.BackColor, taskTextColor, centered: true);
                row.SetSingleContent(instruction);
                AddRow(row);
            }
            else if (task.Definition.Manual)
            {
                var row = new TaskRowPanel(showCheckbox: true, clickable: true);
                var instruction = FormattedText(task.Definition.Instruction, _taskFont!, FontStyle.Regular, row.BackColor, taskTextColor, centered: false);
                var checkBox = new TaskCheckBox(_taskFont!.Height)
                {
                    AccessibleName = instruction.Text,
                    Margin = new Padding(0, 4, 14, 4)
                };

                void CompleteTask()
                {
                    if (task.CheckedByOperator && row.IsCompleted)
                        return;
                    task.CheckedByOperator = true;
                    if (!checkBox.Checked)
                        checkBox.Checked = true;
                    row.SetCompleted();
                    UpdateConfirm();
                }

                checkBox.CheckedChanged += (_, _) =>
                {
                    if (checkBox.Checked)
                        CompleteTask();
                    else if (task.CheckedByOperator)
                        checkBox.Checked = true;
                };
                row.SetManualContent(checkBox, instruction, CompleteTask);
                if (task.CheckedByOperator)
                    CompleteTask();
                AddRow(row);
            }
            else
            {
                var row = new TaskRowPanel(showCheckbox: false, clickable: false);
                var instruction = FormattedText(task.Definition.Instruction, _taskFont!, FontStyle.Regular, row.BackColor, taskTextColor, centered: false);
                var status = new Label
                {
                    AutoSize = true, Dock = DockStyle.Top, UseMnemonic = false,
                    Font = Font, ForeColor = accentColor, Margin = new Padding(0, 6, 0, 0)
                };
                row.SetAutomatedContent(instruction, status);
                if (task.IsComplete)
                    row.SetCompleted();
                _statusLabels.Add((task, status, row));
                AddRow(row);
            }
        }
        _tasks.ResumeLayout();
    }

    private static List<string> BuildMetadataLines(Incident incident)
    {
        var lines = new List<string>();
        var localTime = incident.Fault.OccurredAt.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
        lines.Add($"Time    : {localTime}");
        if (incident.Fault.Fields.TryGetValue("Path", out var path) && !string.IsNullOrWhiteSpace(path))
            lines.Add($"File    : {path}");
        if (incident.Fault.Fields.TryGetValue("Line", out var line) && !string.IsNullOrWhiteSpace(line))
            lines.Add($"Content : {line.TrimEnd()}");
        if (!string.IsNullOrWhiteSpace(incident.Correlation))
            lines.Add($"Source  : {incident.Correlation}");
        if (incident.Occurrences > 1)
            lines.Add($"Count   : Occurred ×{incident.Occurrences}");
        return lines;
    }

    private static void WrapLabels(Control container)
    {
        void UpdateWidths()
        {
            int contentWidth = container.ClientSize.Width - container.Padding.Horizontal;
            foreach (var label in container.Controls.OfType<Label>())
            {
                var maximum = new Size(Math.Max(1, contentWidth - label.Margin.Horizontal), 0);
                if (label.MaximumSize != maximum)
                    label.MaximumSize = maximum;
            }
        }

        container.Layout += (_, _) => UpdateWidths();
        UpdateWidths();
    }

    private static RichTextBox FormattedText(string markup, Font baseFont, FontStyle baseStyle, Color backColor, Color foreColor, bool centered)
    {
        var view = new RichTextBox
        {
            ReadOnly = true, DetectUrls = false, TabStop = false, BorderStyle = BorderStyle.None, WordWrap = true,
            ScrollBars = RichTextBoxScrollBars.None, BackColor = backColor, ForeColor = foreColor,
            Font = baseFont, Height = baseFont.Height + 6,
            Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top,
            Margin = new Padding(0, 0, 0, 4)
        };
        view.ContentsResized += (_, e) => view.Height = Math.Max(baseFont.Height, e.NewRectangle.Height) + 4;
        foreach (var (text, style) in ReminderText.Runs(markup))
        {
            using var font = new Font(baseFont, baseStyle | style);
            view.SelectionFont = font;
            view.SelectionColor = foreColor;
            view.AppendText(text);
            view.Select(view.TextLength, 0);
        }
        if (centered)
        {
            view.SelectAll();
            view.SelectionAlignment = HorizontalAlignment.Center;
        }
        view.Select(0, 0);
        return view;
    }

    private void AddRow(Control control)
    {
        var row = _tasks.RowCount++;
        _tasks.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        _tasks.Controls.Add(control, 0, row);
    }

    private void UpdateConfirm()
    {
        bool enabled = !IsSaving && _queue.CanConfirm(_wwid.Text);
        _confirm.Enabled = enabled;
        if (!SystemInformation.HighContrast)
        {
            _confirm.BackColor = enabled ? ConfirmBlue : ConfirmDisabledBack;
            _confirm.ForeColor = enabled ? Color.White : ConfirmDisabledFore;
            _confirm.FlatAppearance.BorderColor = enabled ? ConfirmBlueBorder : TaskRowBorder;
        }
    }

    private void ClearExpiredAutofill()
    {
        if (!IsSaving && _autofillTimer.Enabled && _queue.AutofillWwid.Length == 0)
            _wwid.Clear();
    }

    private async Task ConfirmAsync()
    {
        ClearExpiredAutofill();
        if (!_confirm.Enabled || _shown is null)
            return;

        IsSaving = true;
        _wwid.ReadOnly = true;
        _tasks.Enabled = false;
        _saveError.Visible = false;
        UpdateConfirm();
        try
        {
            await _queue.ConfirmAsync(_wwid.Text);
            QueueChanged?.Invoke();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _saveError.Text = $"Could not write the daily log. Check folder access and retry. {ex.Message}";
            _saveError.Visible = true;
        }
        finally
        {
            IsSaving = false;
            _wwid.ReadOnly = false;
            _tasks.Enabled = true;
            UpdateConfirm();
        }
    }

    internal sealed class WarningTriangleIcon : Control
    {
        private Color _triangleColor = WarningAmber;
        private Color _markColor = AlertRed;

        [DesignerSerializationVisibility(DesignerSerializationVisibility.Hidden)]
        public Color TriangleColor
        {
            get => _triangleColor;
            set
            {
                if (_triangleColor == value) return;
                _triangleColor = value;
                Invalidate();
            }
        }

        [DesignerSerializationVisibility(DesignerSerializationVisibility.Hidden)]
        public Color MarkColor
        {
            get => _markColor;
            set
            {
                if (_markColor == value) return;
                _markColor = value;
                Invalidate();
            }
        }

        public WarningTriangleIcon()
        {
            Size = new Size(44, 44);
            TabStop = false;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                     ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            g.Clear(BackColor);
            g.SmoothingMode = SmoothingMode.AntiAlias;

            float pad = Math.Max(3f, Math.Min(Width, Height) * 0.08f);
            float w = Width - pad * 2f;
            float h = Height - pad * 2f;
            PointF[] triangle =
            [
                new PointF(Width / 2f, pad),
                new PointF(Width - pad, Height - pad),
                new PointF(pad, Height - pad)
            ];

            using var fill = new SolidBrush(_triangleColor);
            using var border = new Pen(_triangleColor, Math.Max(2f, w * 0.08f)) { LineJoin = LineJoin.Round };
            g.FillPolygon(fill, triangle);
            g.DrawPolygon(border, triangle);

            float cx = Width / 2f;
            float barWidth = Math.Max(3f, w * 0.12f);
            float barTop = pad + h * 0.34f;
            float barBottom = pad + h * 0.68f;
            using var markPen = new Pen(_markColor, barWidth)
            {
                StartCap = LineCap.Round,
                EndCap = LineCap.Round
            };
            g.DrawLine(markPen, cx, barTop, cx, barBottom);

            float dotRadius = Math.Max(1.8f, barWidth * 0.6f);
            float dotY = pad + h * 0.82f;
            using var markBrush = new SolidBrush(_markColor);
            g.FillEllipse(markBrush, cx - dotRadius, dotY - dotRadius, dotRadius * 2f, dotRadius * 2f);
        }
    }

    internal sealed class TaskRowPanel : TableLayoutPanel
    {
        private Color _borderColor;
        private readonly List<Control> _syncBackground = [];

        public bool IsCompleted { get; private set; }

        public TaskRowPanel(bool showCheckbox, bool clickable)
        {
            Name = "TaskRow";
            Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Padding = new Padding(16, 14, 16, 14);
            Margin = new Padding(0, 0, 0, 12);
            BackColor = SystemInformation.HighContrast ? SystemColors.Window : TaskRowBack;
            _borderColor = SystemInformation.HighContrast ? SystemColors.WindowFrame : TaskRowBorder;
            ColumnCount = showCheckbox ? 2 : 1;
            if (showCheckbox)
            {
                ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            }
            else
                ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            if (clickable)
                Cursor = Cursors.Hand;
            SetStyle(ControlStyles.ResizeRedraw, true);
        }

        public void SetSingleContent(RichTextBox instruction)
        {
            RowCount = 1;
            RowStyles.Add(new RowStyle(SizeType.AutoSize));
            Controls.Add(instruction, 0, 0);
            _syncBackground.Add(instruction);
        }

        public void SetManualContent(CheckBox checkBox, RichTextBox instruction, Action onComplete)
        {
            RowCount = 1;
            RowStyles.Add(new RowStyle(SizeType.AutoSize));
            checkBox.Anchor = AnchorStyles.Left;
            checkBox.Cursor = Cursors.Hand;
            instruction.Cursor = Cursors.Hand;
            Controls.Add(checkBox, 0, 0);
            Controls.Add(instruction, 1, 0);
            _syncBackground.Add(checkBox);
            _syncBackground.Add(instruction);

            MouseDown += (_, e) => { if (e.Button == MouseButtons.Left) onComplete(); };
            Click += (_, _) => onComplete();
            instruction.MouseDown += (_, e) => { if (e.Button == MouseButtons.Left) onComplete(); };
            instruction.Click += (_, _) => onComplete();
        }

        public void SetAutomatedContent(RichTextBox instruction, Label status)
        {
            RowCount = 2;
            RowStyles.Add(new RowStyle(SizeType.AutoSize));
            RowStyles.Add(new RowStyle(SizeType.AutoSize));
            Controls.Add(instruction, 0, 0);
            Controls.Add(status, 0, 1);
            WrapLabels(this);
            _syncBackground.Add(instruction);
            _syncBackground.Add(status);
        }

        public void SetCompleted()
        {
            if (IsCompleted)
                return;
            IsCompleted = true;
            var bg = SystemInformation.HighContrast ? SystemColors.Highlight : CompletedGreen;
            var fg = SystemInformation.HighContrast ? SystemColors.HighlightText : SystemColors.WindowText;
            BackColor = bg;
            _borderColor = SystemInformation.HighContrast ? SystemColors.HighlightText : CompletedBorderGreen;
            Cursor = Cursors.Default;
            foreach (var control in _syncBackground)
            {
                control.BackColor = bg;
                control.ForeColor = fg;
                if (control is RichTextBox rtb)
                {
                    int start = rtb.SelectionStart, length = rtb.SelectionLength;
                    rtb.SelectAll();
                    rtb.SelectionColor = fg;
                    rtb.Select(start, length);
                }
                control.Cursor = Cursors.Default;
            }
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using var pen = new Pen(_borderColor, IsCompleted ? 3 : 1);
            var rect = new Rectangle(1, 1, Width - 3, Height - 3);
            e.Graphics.DrawRectangle(pen, rect);
        }
    }

    private sealed class TaskCheckBox : CheckBox
    {
        public TaskCheckBox(int taskFontHeight)
        {
            int size = Math.Max(24, Math.Min(42, (int)(taskFontHeight * 0.85)));
            AutoSize = false;
            Size = new Size(size, size);
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
        }

        protected override void OnPaint(PaintEventArgs pevent)
        {
            var g = pevent.Graphics;
            g.Clear(BackColor);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            int box = Math.Min(Width, Height) - 4;
            var rect = new Rectangle((Width - box) / 2, (Height - box) / 2, box, box);

            if (Checked)
            {
                using var fill = new SolidBrush(SystemInformation.HighContrast ? SystemColors.Highlight : CompletedBorderGreen);
                g.FillRectangle(fill, rect);
                using var checkPen = new Pen(Color.White, Math.Max(3f, box / 7f))
                {
                    StartCap = LineCap.Round,
                    EndCap = LineCap.Round,
                    LineJoin = LineJoin.Round
                };
                g.DrawLines(checkPen,
                [
                    new PointF(rect.Left + box * 0.22f, rect.Top + box * 0.52f),
                    new PointF(rect.Left + box * 0.42f, rect.Top + box * 0.74f),
                    new PointF(rect.Left + box * 0.78f, rect.Top + box * 0.28f)
                ]);
            }
            else
            {
                using var fill = new SolidBrush(SystemColors.Window);
                using var border = new Pen(SystemInformation.HighContrast ? SystemColors.WindowText : Color.FromArgb(220, 225, 230), 2);
                g.FillRectangle(fill, rect);
                g.DrawRectangle(border, rect);
            }
        }
    }

    private sealed class StackedAlertForm : AlertFormBase
    {
        private const int WsExNoActivate = 0x08000000;
        private const int WmMouseActivate = 0x0021;
        private const int MaNoActivate = 3;

        private readonly Action _onActivatedRequest;
        private readonly Label _banner = new()
        {
            Text = "ATTENTION", AutoSize = true, Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleCenter, Margin = Padding.Empty, Padding = new Padding(8)
        };
        private readonly Label _title = new()
        {
            AutoSize = true, Dock = DockStyle.Top, UseMnemonic = false,
            TextAlign = ContentAlignment.MiddleCenter, Margin = new Padding(0, 12, 0, 10)
        };
        private readonly Label _summary = new()
        {
            AutoSize = true, Dock = DockStyle.Top, UseMnemonic = false,
            TextAlign = ContentAlignment.MiddleCenter
        };
        private readonly Label _badge = new()
        {
            AutoSize = true, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleRight, Margin = new Padding(0, 2, 2, 10)
        };
        private Incident? _incident;
        private int _position;
        private int _total;
        private bool _allowClose;
        private Font? _bodyFont;
        private Font? _headerFont;
        private Font? _titleFont;

        protected override bool AllowUserClose => _allowClose;
        protected override bool ShowWithoutActivation => true;

        protected override CreateParams CreateParams
        {
            get
            {
                var cp = base.CreateParams;
                cp.ExStyle |= WsExNoActivate;
                return cp;
            }
        }

        public StackedAlertForm(Action onActivatedRequest) : base(AlertRed)
        {
            _onActivatedRequest = onActivatedRequest;

            var root = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(32, 20, 32, 24), ColumnCount = 1, RowCount = 3 };
            root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            root.Controls.Add(_banner, 0, 0);
            root.Controls.Add(_badge, 0, 1);

            _title.ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : TitleYellow;
            _summary.ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : AccentGold;

            var card = new Panel
            {
                Dock = DockStyle.Fill, Padding = new Padding(16), Margin = Padding.Empty,
                BackColor = BackColor, ForeColor = ForeColor
            };
            card.Controls.Add(_summary);
            card.Controls.Add(_title);
            WrapLabels(card);
            root.Controls.Add(card, 0, 2);
            WrapLabels(root);
            Controls.Add(root);
        }

        public void ShowIncident(Incident incident, int position, int total)
        {
            if (ReferenceEquals(_incident, incident) && _position == position && _total == total)
                return;
            _incident = incident;
            _position = position;
            _total = total;

            var wf = incident.Workflow;
            if (_bodyFont == null || _bodyFont.OriginalFontName != wf.FontFamily || _bodyFont.Size != wf.FontSize ||
                _titleFont?.Size != wf.EffectiveTitleFontSize)
            {
                var oldBody = _bodyFont;
                var oldHeader = _headerFont;
                var oldTitle = _titleFont;
                Font = _bodyFont = new Font(wf.FontFamily, wf.FontSize);
                _banner.Font = _headerFont = new Font(Font.FontFamily, Font.Size * 2f, FontStyle.Bold);
                _title.Font = _titleFont = new Font(Font.FontFamily, wf.EffectiveTitleFontSize, FontStyle.Bold);
                oldBody?.Dispose();
                oldHeader?.Dispose();
                oldTitle?.Dispose();
            }

            _badge.Text = $"Alert {position} of {total}";
            _title.Text = wf.PlainTitle;
            _summary.Text = string.Join(Environment.NewLine,
                incident.Tasks.Select(t => ReminderText.Plain(t.Definition.Instruction)));
        }

        public void ForceClose()
        {
            _allowClose = true;
            Close();
            Dispose();
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WmMouseActivate)
            {
                m.Result = (IntPtr)MaNoActivate;
                BeginInvoke(_onActivatedRequest);
                return;
            }
            base.WndProc(ref m);
        }

        protected override void Dispose(bool disposing)
        {
            base.Dispose(disposing);
            if (disposing)
            {
                _bodyFont?.Dispose();
                _headerFont?.Dispose();
                _titleFont?.Dispose();
            }
        }
    }
}
