using System.Text.Json.Serialization;
using System.Xml.Linq;

namespace OneClickReminder;

public sealed record EventSignature(string Channel, string Provider, int? EventId,
    Dictionary<string, string>? Fields)
{
    public bool Matches(MachineEvent occurrence) =>
        string.Equals(Channel, occurrence.Channel, StringComparison.OrdinalIgnoreCase) &&
        string.Equals(Provider, occurrence.Provider, StringComparison.OrdinalIgnoreCase) &&
        EventId == occurrence.EventId &&
        (Fields is null || Fields.All(field => occurrence.Fields.TryGetValue(field.Key, out var value) &&
            value == field.Value));

    public void Validate(string label)
    {
        if (string.IsNullOrWhiteSpace(Channel) || string.IsNullOrWhiteSpace(Provider) || EventId is null or < 0 or > 65535)
            throw new InvalidDataException($"{label} needs a channel, provider and Windows event ID.");
        if (Fields?.Any(field => string.IsNullOrWhiteSpace(field.Key) || field.Value is null) == true)
            throw new InvalidDataException($"{label} has an invalid EventData field match.");
    }
}

public sealed record MachineEvent(string Channel, string Provider, int EventId, long? RecordId,
    DateTimeOffset OccurredAt, IReadOnlyDictionary<string, string> Fields)
{
    public bool Follows(MachineEvent earlier) =>
        OccurredAt > earlier.OccurredAt ||
        (OccurredAt == earlier.OccurredAt && RecordId > earlier.RecordId &&
         string.Equals(Channel, earlier.Channel, StringComparison.OrdinalIgnoreCase));

    public static IReadOnlyDictionary<string, string> ReadFields(string xml)
    {
        var root = XElement.Parse(xml);
        var ns = root.Name.Namespace;
        var data = root.Element(ns + "EventData");
        return data?.Elements(ns + "Data")
            .Where(element => !string.IsNullOrEmpty((string?)element.Attribute("Name")))
            .GroupBy(element => (string)element.Attribute("Name")!)
            .Where(group => group.Count() == 1)
            .ToDictionary(group => group.Key, group => group.Single().Value) ?? [];
    }
}

public sealed record TaskDefinition(string Id, string Instruction, string? Checker,
    EventSignature? Detection, EventSignature? Completion)
{
    internal Type? CheckerType { get; set; }
    internal string? LoadError { get; set; }
    internal bool Manual => CheckerType is null && LoadError is null;
}

internal sealed record Workflow(string Title, string? Details,
    EventSignature? Trigger, string? CorrelationField, TaskDefinition[] Tasks, LogFileDefinition? LogFile = null) : AppSettings
{
    public string FontFamily { get; init; } = "Segoe UI";
    public float FontSize { get; init; } = 20;
    public float? TitleFontSize { get; init; }
    public int WwidAutofillMinutes { get; init; } = 30;
    public string WwidInstruction { get; init; } = "Please resolve accordingly and enter your 8-digit WWID before continuing.";
    internal float EffectiveTitleFontSize => TitleFontSize ?? FontSize * 3.8f;
    internal string PlainTitle => ReminderText.Plain(Title);
    // Accept older workflows with requireWwid while enforcing WWID for all errors.
    [JsonIgnore] public bool RequireWwid => true;
    public string LogChannel => $"Logfile:{PlainTitle}";

    public bool Matches(MachineEvent occurrence) => Trigger?.Matches(occurrence) ??
        (occurrence.Channel == LogChannel && occurrence.Provider == "Logfile" && occurrence.EventId == 0);

    public void BindCheckers(string taskDirectory, Action<string> report)
    {
        foreach (var task in Tasks)
            CheckerLoader.Bind(task, taskDirectory, message => report($"{PlainTitle}/{task.Id}: {message}"));
    }

    internal override void Validate()
    {
        base.Validate();
        if (WwidAutofillMinutes < 0 || WwidInstruction is null)
            throw new InvalidDataException("Use non-negative wwidAutofillMinutes and a text wwidInstruction.");
        if (string.IsNullOrWhiteSpace(FontFamily) || float.IsNaN(FontSize) || float.IsInfinity(FontSize) || FontSize <= 0)
            throw new InvalidDataException("Specify an installed fontFamily and a positive fontSize in points.");
        if (TitleFontSize is not null && (float.IsNaN(TitleFontSize.Value) || float.IsInfinity(TitleFontSize.Value) || TitleFontSize.Value <= 0))
            throw new InvalidDataException("titleFontSize must be a positive number in points.");
        if (Title is null || string.IsNullOrWhiteSpace(PlainTitle) || Tasks is not { Length: > 0 })
            throw new InvalidDataException("Expected a title and at least one task.");
        if ((Trigger is null) == (LogFile is null))
            throw new InvalidDataException("Specify exactly one trigger or logFile source.");
        Trigger?.Validate($"Trigger for '{PlainTitle}'");
        LogFile?.Validate();
        if (CorrelationField is not null && string.IsNullOrWhiteSpace(CorrelationField))
            throw new InvalidDataException("Correlation field must be a named EventData field.");

        var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var task in Tasks)
        {
            if (task is null || string.IsNullOrWhiteSpace(task.Id) || string.IsNullOrWhiteSpace(task.Instruction) || !ids.Add(task.Id))
                throw new InvalidDataException("Each task needs a unique ID and instructions.");
            task.Detection?.Validate($"Detection for '{task.Id}'");
            task.Completion?.Validate($"Completion for '{task.Id}'");
        }
    }

    public IEnumerable<EventSignature> Signatures()
    {
        if (Trigger is not null)
            yield return Trigger;
        foreach (var task in Tasks.Where(task => task.CheckerType is not null))
        {
            if (task.Detection is not null)
                yield return task.Detection;
            if (task.Completion is not null)
                yield return task.Completion;
        }
    }
}
