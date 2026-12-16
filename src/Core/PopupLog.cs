using System.Text.RegularExpressions;

namespace OneClickReminder;

internal static class PopupLog
{
    private const string Checked = " | PopupCheck=complete";
    private static readonly Regex Entry = new(
        @"^\[(?<time>[^\]]+)\] \[(?:INFO|WARN)\] \[OneClickReminder\] " +
        @"(?<event>POPUP|RESOLVED|DISMISSED|INTERRUPTED|UNRESOLVED) \| " +
        @"(?:.*? \| )?Error=(?<error>.+) \| Incident=(?<id>[\da-fA-F-]{36})" +
        @"(?:(?: \| Details=.*)? \| State=(?<state>ON|OFF))?$",
#if NET7_0_OR_GREATER
        RegexOptions.NonBacktracking);
#else
        RegexOptions.Compiled, TimeSpan.FromSeconds(1));
#endif

    public static void Start(DailyLogger logger, string startup, List<string> warnings)
    {
        try
        {
            foreach (var entry in FindUnclosed(logger.DirectoryPath))
                logger.Warn($"UNRESOLVED | Abrupt stop suspected | WWID=NONE | StartedAt={entry.Value.Time} | " +
                    $"StoppedAt=UNKNOWN | Error={entry.Value.Error} | Incident={entry.Key} | State=OFF");
            logger.Info(startup + Checked);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            warnings.Add($"Could not check or write the daily log: {ex.Message}");
        }
    }

    private static Dictionary<Guid, (string Time, string Error)> FindUnclosed(string directory)
    {
        var open = new Dictionary<Guid, (string, string)>();
        if (!Directory.Exists(directory))
            return open;

        // The previous successful startup already accounted for everything before it.
        // Read back across midnight, including days when the application was offline.
        var closed = new HashSet<Guid>();
        foreach (var file in Directory.EnumerateFiles(directory, "oneclick-reminder-????-??-??.log").OrderByDescending(path => path))
        {
            foreach (var line in File.ReadLines(file).Reverse())
            {
                if (line.EndsWith(Checked, StringComparison.Ordinal) &&
                    line.Contains("[INFO] [OneClickReminder] Started (", StringComparison.Ordinal))
                    return open;
                var match = Entry.Match(line);
                if (!match.Success || !Guid.TryParseExact(match.Groups["id"].Value, "D", out var id))
                    continue;
                // Older daily logs ended at the incident ID, before State was added.
                string state = match.Groups["state"].Value;
                if (match.Groups["event"].Value == "POPUP")
                {
                    if (state != "OFF" && !closed.Contains(id))
                        open[id] = (match.Groups["time"].Value, match.Groups["error"].Value);
                }
                else if (state != "ON")
                    closed.Add(id);
            }
        }
        return open;
    }
}
