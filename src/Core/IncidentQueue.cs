using System.Globalization;
using System.Text.Json;
using System.Threading.Channels;

namespace OneClickReminder;

internal sealed class IncidentTask(TaskDefinition definition)
{
    public TaskDefinition Definition { get; } = definition;
    public bool CheckedByOperator { get; set; }
    private Channel<MachineEvent>? _events;
    private Task<string?>? _verification;
    private string? _streamError;

    public string? Error => Definition.LoadError ?? _streamError ??
        (_verification?.Status == TaskStatus.RanToCompletion ? _verification.Result : null);

    public bool IsComplete => Definition.Manual ? CheckedByOperator :
        _verification?.Status == TaskStatus.RanToCompletion && Error is null;

    public bool IsAvailable(ISet<string> online) => Error is null &&
        (Definition.Detection is null || online.Contains(Definition.Detection.Channel)) &&
        (Definition.Completion is null || online.Contains(Definition.Completion.Channel));

    public void Start(MachineEvent fault, CancellationToken cancellation, Action changed)
    {
        if (Definition.CheckerType is not { } type)
            return;

        _events = Channel.CreateBounded<MachineEvent>(256);
        _verification = Task.Run(async () =>
        {
            try
            {
                cancellation.ThrowIfCancellationRequested();
                var checker = (ITaskChecker)Activator.CreateInstance(type)!;
#if NETCOREAPP
                var stream = _events.Reader.ReadAllAsync(cancellation);
#else
                var stream = ReadAllEventsAsync(_events.Reader, cancellation);
#endif
                await checker.VerifyAsync(Definition, fault, stream, cancellation);
                return (string?)null;
            }
            catch (Exception ex)
            {
                return ex.GetBaseException().Message;
            }
        });
        _ = _verification.ContinueWith(_ =>
        {
            if (!cancellation.IsCancellationRequested)
                changed();
        }, TaskScheduler.Default);
    }

    public bool Observe(MachineEvent occurrence)
    {
        if (_events is null || _verification!.IsCompleted || _streamError is not null ||
            (Definition.Detection?.Matches(occurrence) != true && Definition.Completion?.Matches(occurrence) != true))
            return false;
        if (_events.Writer.TryWrite(occurrence))
            return false;
        _streamError = "Checker could not keep up with incoming events.";
        _events.Writer.TryComplete(new InvalidOperationException(_streamError));
        return true;
    }
#if !NETCOREAPP
    private static async IAsyncEnumerable<MachineEvent> ReadAllEventsAsync(
        ChannelReader<MachineEvent> reader,
        [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken cancellation)
    {
        while (await reader.WaitToReadAsync(cancellation).ConfigureAwait(false))
        {
            while (reader.TryRead(out var item))
                yield return item;
        }
    }
#endif
}

internal sealed class Incident
{
    private readonly CancellationTokenSource _stop = new();
    public Guid Id { get; } = Guid.NewGuid();
    public Workflow Workflow { get; }
    public MachineEvent Fault { get; }
    public string? Correlation { get; }
    public IncidentTask[] Tasks { get; }
    public int Occurrences { get; set; } = 1;
    public long? ShownAt { get; set; }
    public bool Saving { get; set; }

    public Incident(Workflow workflow, MachineEvent fault, string? correlation)
    {
        Workflow = workflow;
        Fault = fault;
        Correlation = correlation;
        Tasks = workflow.Tasks.Select(task => new IncidentTask(task)).ToArray();
        if (Tasks.Length == 1 && Tasks[0].Definition.Manual)
            Tasks[0].CheckedByOperator = true;
    }

    public void Start(Action changed)
    {
        foreach (var task in Tasks)
            task.Start(Fault, _stop.Token, changed);
    }

    public async Task StopAsync()
    {
#if NET8_0_OR_GREATER
        await _stop.CancelAsync().ConfigureAwait(false);
#else
        _stop.Cancel();
        await Task.CompletedTask;
#endif
        _stop.Dispose();
    }

    public bool Observe(MachineEvent occurrence)
    {
        if (!occurrence.Follows(Fault) ||
            (Workflow.CorrelationField is { } field &&
             (!occurrence.Fields.TryGetValue(field, out var value) || value != Correlation)))
            return false;

        bool changed = false;
        foreach (var task in Tasks)
            changed |= task.Observe(occurrence);
        return changed;
    }
}

internal sealed class IncidentQueue(IReadOnlyList<Workflow> workflows, TimeProvider clock, Action verified,
    DailyLogger logger) : IDisposable
{
    private const string DebugCode = "19570831";
    private readonly List<Incident> _incidents = [];
    private (long StartedAt, string Wwid)? _autofill;
    public string? LogError { get; private set; }
    private DateTimeOffset? _pendingOn;

    public IReadOnlyList<Incident> Incidents => _incidents;
    public Incident? Current => _incidents.Count == 0 ? null : _incidents[0];

    public bool Receive(MachineEvent occurrence)
    {
        bool changed = false;
        foreach (var incident in _incidents)
            changed |= incident.Observe(occurrence);

        foreach (var workflow in workflows.Where(workflow => workflow.Matches(occurrence)))
        {
            string? correlation = null;
            if (workflow.CorrelationField is { } field &&
                (!occurrence.Fields.TryGetValue(field, out correlation) || string.IsNullOrWhiteSpace(correlation)))
                continue;

            var existing = _incidents.Find(incident => !incident.Saving &&
                incident.Workflow == workflow && incident.Correlation == correlation);
            if (existing is null)
            {
                var incident = new Incident(workflow, occurrence, correlation);
                _incidents.Add(incident);
                incident.Start(verified);
            }
            else
                existing.Occurrences++;
            changed = true;
        }
        return changed;
    }

    public string AutofillWwid
    {
        get
        {
            if (Current is not { } incident || _autofill is not { } prior)
                return string.Empty;
            return clock.GetElapsedTime(prior.StartedAt).TotalMinutes < incident.Workflow.WwidAutofillMinutes
                ? prior.Wwid : string.Empty;
        }
    }

    public void MarkShown(Incident incident)
    {
        if (incident.ShownAt is not null)
            return;
        incident.ShownAt = clock.GetTimestamp();
        _pendingOn = clock.GetLocalNow();
        try
        {
            WritePendingOn(incident);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            LogError = $"Popup ON pending for incident {incident.Id}. {ex.Message}";
        }
    }

    private void WritePendingOn(Incident incident)
    {
        if (_pendingOn is not { } timestamp)
            return;
        logger.Write("INFO", $"POPUP | {Identity(incident)} | State=ON", timestamp);
        _pendingOn = null;
        LogError = null;
    }

    private static string Identity(Incident incident) =>
        $"Error={JsonSerializer.Serialize(incident.Workflow.PlainTitle)} | Incident={incident.Id}";

    public bool CanConfirm(string wwid) => Current is { Saving: false } incident &&
        wwid.Length == 8 && wwid.All(c => c is >= '0' and <= '9') &&
        (wwid == DebugCode || incident.Tasks.All(task => task.IsComplete));

    public async Task ConfirmAsync(string wwid)
    {
        if (!CanConfirm(wwid))
            throw new InvalidOperationException("Complete the tasks and enter an eight-digit WWID.");

        var incident = Current!;
        bool debug = wwid == DebugCode;
        bool startWindow = AutofillWwid != wwid;
        incident.Saving = true;
        try
        {
            WritePendingOn(incident);
            var fault = incident.Fault;
            string action = debug ? "DISMISSED | WWID=DEBUG" : $"RESOLVED | WWID={wwid}";
            var details = JsonSerializer.Serialize(new
            {
                fault.OccurredAt, fault.Channel, fault.Provider, fault.EventId, fault.RecordId,
                incident.Correlation, incident.Occurrences,
                Tasks = incident.Tasks.ToDictionary(t => t.Definition.Id,
                    t => !t.IsComplete ? "pending" : t.Definition.Manual ? "manual" : "verified")
            });
            string line = $"{action} | Duration={Duration(incident)} | {Identity(incident)} | Details={details} | State=OFF";
            await Task.Run(() => logger.Write(debug ? "WARN" : "INFO", line));
            // Reusing the same WWID must not extend the operator's window.
            if (debug || incident.Workflow.WwidAutofillMinutes == 0)
                _autofill = null;
            else if (startWindow)
                _autofill = (clock.GetTimestamp(), wwid);
        }
        finally
        {
            incident.Saving = false;
        }
        _incidents.RemoveAt(0);
        _ = incident.StopAsync();
    }

    private string Duration(Incident incident)
    {
        var elapsed = incident.ShownAt is { } start ? clock.GetElapsedTime(start) : TimeSpan.Zero;
        if (elapsed < TimeSpan.Zero)
            elapsed = TimeSpan.Zero;
        return string.Format(CultureInfo.InvariantCulture,
            "{0:00}:{1:00}:{2:00} ({3:0.0}s)",
            (int)elapsed.TotalHours, elapsed.Minutes, elapsed.Seconds, elapsed.TotalSeconds);
    }

    public void Dispose()
    {
        if (Current is { ShownAt: not null } active)
            logger.TryWrite("WARN", $"INTERRUPTED | WWID=NONE | Duration={Duration(active)} | {Identity(active)} | State=OFF", out _);
        foreach (var incident in _incidents)
            _ = incident.StopAsync();
        _incidents.Clear();
    }
}
