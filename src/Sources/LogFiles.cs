using System.Text;
using System.Text.RegularExpressions;

namespace OneClickReminder;

internal sealed record LogFileDefinition(
    string Directory,
    string FilePattern,
    string Contains,
    string? FileRegex = null,
    string SelectLatestBy = "name",
    int PollIntervalMs = 500,
    string Encoding = "utf-8",
    bool ReadExisting = false)
{
    public void Validate()
    {
        if (string.IsNullOrWhiteSpace(Directory) || string.IsNullOrWhiteSpace(FilePattern) ||
            FilePattern.Contains('\\') || FilePattern.Contains('/') || FilePattern.Contains("..") ||
            string.IsNullOrWhiteSpace(Contains) || Contains.Contains('\n') || Contains.Contains('\r') ||
            PollIntervalMs is < 100 or > 60000)
            throw new InvalidDataException("logFile needs a directory, filePattern, single-line contains text and pollIntervalMs (100-60000).");
        if (!string.Equals(SelectLatestBy, "name", StringComparison.OrdinalIgnoreCase) &&
            !string.Equals(SelectLatestBy, "lastWrite", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("logFile selectLatestBy must be 'name' or 'lastWrite'.");
        try { _ = BuildFileRegex(); }
        catch (ArgumentException ex) { throw new InvalidDataException($"Invalid logFile fileRegex: {ex.Message}", ex); }
        try { _ = TextEncoding(); }
        catch (ArgumentException ex) { throw new InvalidDataException($"Invalid logFile encoding: {ex.Message}", ex); }
    }

    public Regex? BuildFileRegex() => string.IsNullOrWhiteSpace(FileRegex)
        ? null
        : new Regex(FileRegex, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1));

    public Encoding TextEncoding() => System.Text.Encoding.GetEncoding(Encoding,
        EncoderFallback.ExceptionFallback, DecoderFallback.ExceptionFallback);
}

// Opens the log only while reading so the machine can still reopen it exclusively for each periodic write.
internal sealed class LatestLogReader(Workflow workflow)
{
    private readonly LogFileDefinition _definition = workflow.LogFile!;
    private readonly Regex? _fileRegex = workflow.LogFile!.BuildFileRegex();
    private readonly bool _byLastWrite = string.Equals(workflow.LogFile!.SelectLatestBy, "lastWrite", StringComparison.OrdinalIgnoreCase);
    private readonly Decoder _decoder = workflow.LogFile!.TextEncoding().GetDecoder();
    private readonly StringBuilder _partial = new();
    private readonly byte[] _bytes = new byte[4096];
    private readonly char[] _buffer = new char[8192];
    private long _position;
    private long _lineNumber;
    public string? CurrentPath { get; private set; }

    private string LatestPath()
    {
        string? latest = null;
        string? latestName = null;
        DateTime latestWrite = DateTime.MinValue;

        foreach (string path in Directory.EnumerateFiles(_definition.Directory, _definition.FilePattern))
        {
            string name = Path.GetFileName(path);
            if (_fileRegex is not null && !_fileRegex.IsMatch(name))
                continue;

            if (_byLastWrite)
            {
                DateTime writeTime = File.GetLastWriteTimeUtc(path);
                if (latest is null || writeTime > latestWrite ||
                    (writeTime == latestWrite && string.CompareOrdinal(name, latestName) > 0))
                {
                    latestWrite = writeTime;
                    latestName = name;
                    latest = path;
                }
            }
            else if (latest is null || string.CompareOrdinal(name, latestName) > 0)
            {
                latestName = name;
                latest = path;
            }
        }
        return latest ?? throw new FileNotFoundException($"No log file matches '{_definition.FilePattern}'.");
    }

    public void Poll(Action<MachineEvent> receive)
    {
        string latest = LatestPath();
        if (!string.Equals(latest, CurrentPath, StringComparison.OrdinalIgnoreCase))
        {
            bool first = CurrentPath is null;
            CurrentPath = latest;
            Reset();
            if (first && !_definition.ReadExisting)
                _position = -1;
        }
        ReadNew(receive);
    }

    private void ReadNew(Action<MachineEvent> receive)
    {
        using var stream = new FileStream(CurrentPath!, FileMode.Open, FileAccess.Read,
            FileShare.ReadWrite | FileShare.Delete, bufferSize: 1);
        if (_position < 0)
        {
            _position = stream.Length;
            return;
        }
        if (stream.Length < _position)
            Reset();
        stream.Position = _position;

        // Bound each poll so a continually growing file cannot monopolize monitoring.
        for (int blocks = 0; blocks < 256; blocks++)
        {
            int bytes = stream.Read(_bytes, 0, _bytes.Length);
            if (bytes == 0)
                break;
            int count = _decoder.GetChars(_bytes, 0, bytes, _buffer, 0, flush: false);
            _position += bytes;
            for (int i = 0; i < count; i++)
            {
                if (_buffer[i] == '\n')
                    Emit(receive);
                else if (_partial.Length >= 65536)
                    throw new InvalidDataException("Log line exceeds 65536 characters; check encoding or log format.");
                else
                    _partial.Append(_buffer[i]);
            }
        }
    }

    private void Emit(Action<MachineEvent> receive)
    {
        string line = _partial.ToString().TrimEnd('\r');
        _partial.Clear();
        _lineNumber++;
        if (line.Contains(_definition.Contains, StringComparison.OrdinalIgnoreCase))
            receive(new MachineEvent(workflow.LogChannel, "Logfile", 0, _lineNumber, DateTimeOffset.UtcNow,
                new Dictionary<string, string> { ["Line"] = line, ["Path"] = CurrentPath! }));
    }

    private void Reset()
    {
        _position = 0;
        _lineNumber = 0;
        _partial.Clear();
        _decoder.Reset();
    }
}
internal sealed class LogFiles : IEventSource
{
    private readonly CancellationTokenSource _stop = new();
    private readonly Workflow[] _workflows;
    private readonly Dictionary<string, string> _statuses = [];
    private readonly HashSet<string> _online = [];
    private readonly Action<Action> _dispatch;
    private readonly Action<MachineEvent> _receive;
    private readonly Action _changed;
    private Task[] _workers = [];

    public LogFiles(IEnumerable<Workflow> workflows, Action<Action> dispatch, Action<MachineEvent> receive, Action changed)
    {
        _workflows = workflows.Where(workflow => workflow.LogFile is not null).ToArray();
        _dispatch = dispatch;
        _receive = receive;
        _changed = changed;
        foreach (var workflow in _workflows)
            _statuses[workflow.LogChannel] = "Starting";
    }

    public ISet<string> OnlineChannels => _online;
    public bool HasUnavailableSources => _online.Count < _workflows.Length;
    public string Status => string.Join(Environment.NewLine, _statuses.Select(pair => $"{pair.Key}: {pair.Value}"));

    public void Start() => _workers = _workflows.Select(workflow => Task.Run(async () =>
    {
        var reader = new LatestLogReader(workflow);
        while (!_stop.IsCancellationRequested)
        {
            try
            {
                reader.Poll(occurrence => _dispatch(() => _receive(occurrence)));
                SetStatus(workflow, $"Following {reader.CurrentPath} (checked every {workflow.LogFile!.PollIntervalMs} ms; reminders wait for the machine to write the line)", true);
            }
            catch (Exception ex) when (ex is InvalidDataException or DecoderFallbackException)
            {
                SetStatus(workflow, $"Stopped; fix configuration and restart: {ex.Message}", false);
                return;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Security.SecurityException)
            {
                SetStatus(workflow, $"Unavailable; retrying: {ex.Message}", false);
            }
            try { await Task.Delay(workflow.LogFile!.PollIntervalMs, _stop.Token); }
            catch (OperationCanceledException) when (_stop.IsCancellationRequested) { return; }
        }
    })).ToArray();

    private void SetStatus(Workflow workflow, string status, bool online) => _dispatch(() =>
    {
        if (_statuses[workflow.LogChannel] == status && _online.Contains(workflow.LogChannel) == online)
            return;
        _statuses[workflow.LogChannel] = status;
        if (online) _online.Add(workflow.LogChannel);
        else _online.Remove(workflow.LogChannel);
        _changed();
    });

    public void Dispose()
    {
        _stop.Cancel();
        // A remote filesystem call may block; do not block the operator desktop during exit.
        _ = Task.WhenAll(_workers).ContinueWith(_ => _stop.Dispose(), TaskScheduler.Default);
    }
}
