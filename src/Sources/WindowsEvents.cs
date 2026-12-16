using System.Diagnostics.Eventing.Reader;
using System.Xml;

namespace OneClickReminder;

internal sealed class WindowsEvents : IEventSource
{
    private sealed class ChannelSubscription(string channel, int[] eventIds)
    {
        public string Channel { get; } = channel;
        public int[] EventIds { get; } = eventIds;
        public EventLogWatcher? Watcher { get; set; }
        public string? Error { get; set; }
    }

    private readonly ChannelSubscription[] _channels;
    private readonly Action<Action> _dispatch;
    private readonly Action<MachineEvent> _receive;
    private readonly Action _statusChanged;
    private readonly System.Windows.Forms.Timer _retry = new() { Interval = 5000 };

    public WindowsEvents(IEnumerable<EventSignature> signatures, Action<Action> dispatch,
        Action<MachineEvent> receive, Action statusChanged)
    {
        _channels = signatures.GroupBy(signature => signature.Channel, StringComparer.OrdinalIgnoreCase)
            .Select(group => new ChannelSubscription(group.Key, group.Select(signature => signature.EventId!.Value)
                .Distinct().ToArray())).ToArray();
        _dispatch = dispatch;
        _receive = receive;
        _statusChanged = statusChanged;
        _retry.Tick += (_, _) => Start();
    }

    public ISet<string> OnlineChannels => new HashSet<string>(
        _channels.Where(channel => channel.Watcher is not null).Select(channel => channel.Channel),
        StringComparer.OrdinalIgnoreCase);

    public bool HasUnavailableSources => _channels.Any(channel => channel.Watcher is null);

    public string Status => _channels.Length == 0 ? "" : string.Join(Environment.NewLine,
        _channels.Select(channel => $"{channel.Channel}: {channel.Error ?? "Listening"}"));

    public void Start()
    {
        foreach (var channel in _channels.Where(channel => channel.Watcher is null))
        {
            try
            {
                // Keep the native query below Windows Event Log's XPath expression limit.
                string? xpath = channel.EventIds.Length <= 16
                    ? $"*[System[({string.Join(" or ", channel.EventIds.Select(id => $"EventID={id}"))})]]"
                    : null;
                var query = new EventLogQuery(channel.Channel, PathType.LogName, xpath);
                var watcher = new EventLogWatcher(query, null, readExistingEvents: false);
                channel.Watcher = watcher;
                channel.Error = null;
                watcher.EventRecordWritten += (_, args) => OnRecord(channel, watcher, args);
                watcher.Enabled = true;
            }
            catch (Exception ex) when (ex is EventLogException or UnauthorizedAccessException)
            {
                Disconnect(channel, ex.Message);
            }
        }
        _retry.Enabled = _channels.Any(channel => channel.Watcher is null);
        _statusChanged();
    }

    private void OnRecord(ChannelSubscription channel, EventLogWatcher watcher, EventRecordWrittenEventArgs args)
    {
        using var record = args.EventRecord;
        if (args.EventException is { } error)
        {
            HandleReadFailure(channel, watcher, error.Message);
            return;
        }
        if (record is null)
            return;

        try
        {
            if (!channel.EventIds.Contains(record.Id) || record.TimeCreated is not { } occurredAt)
                return;
            var occurrence = new MachineEvent(channel.Channel, record.ProviderName ?? string.Empty, record.Id,
                record.RecordId, occurredAt, MachineEvent.ReadFields(record.ToXml()));
            _dispatch(() => _receive(occurrence));
        }
        catch (Exception ex) when (ex is EventLogException or XmlException)
        {
            HandleReadFailure(channel, watcher, ex.Message);
        }
    }

    private void HandleReadFailure(ChannelSubscription channel, EventLogWatcher watcher, string error) =>
        _dispatch(() =>
        {
            if (!ReferenceEquals(channel.Watcher, watcher))
                return;
            Disconnect(channel, error);
            _retry.Start();
            _statusChanged();
        });

    private static void Disconnect(ChannelSubscription channel, string error)
    {
        var watcher = channel.Watcher;
        channel.Watcher = null;
        channel.Error = error;
        watcher?.Dispose();
    }

    public void Dispose()
    {
        _retry.Dispose();
        foreach (var channel in _channels)
            channel.Watcher?.Dispose();
    }
}
