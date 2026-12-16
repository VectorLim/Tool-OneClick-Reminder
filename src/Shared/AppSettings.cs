using System.Text.Json;
using System.Text.Json.Serialization;

namespace OneClickReminder;

// The emergency stop tool reads only the shared fields of the machine profile.
internal record AppSettings
{
    public string? LogsDirectory { get; init; }
    public bool? Demo { get; init; }
    public bool? Preview { get; init; }

    internal virtual void Validate()
    {
        if (LogsDirectory is { } directory && string.IsNullOrWhiteSpace(directory))
            throw new InvalidDataException("Use a path or null for logsDirectory.");
    }

    public static (T Profile, string FilePath, string Logs, bool Demo, bool Preview)
        Load<T>(string baseDirectory, string[] args) where T : AppSettings
    {
        string location = baseDirectory;
        try
        {
            var files = Directory.EnumerateFiles(baseDirectory, "*.json")
                .Where(path => !path.EndsWith(".deps.json", StringComparison.OrdinalIgnoreCase) &&
                               !path.EndsWith(".runtimeconfig.json", StringComparison.OrdinalIgnoreCase))
                .Take(2).ToArray();
            if (files.Length != 1)
                throw new InvalidDataException("Keep exactly one machine JSON file beside the EXE.");
            location = files[0];
            var options = new JsonSerializerOptions(JsonSerializerDefaults.Web)
            {
                UnmappedMemberHandling = typeof(T) == typeof(AppSettings)
                    ? JsonUnmappedMemberHandling.Skip : JsonUnmappedMemberHandling.Disallow
            };
            var profile = JsonSerializer.Deserialize<T>(File.ReadAllText(location), options)
                ?? throw new InvalidDataException("Expected a machine profile.");
            profile.Validate();
            bool demo = profile.Demo ?? args.Contains("--demo");
            bool preview = profile.Preview ?? args.Contains("--preview");
            string logs = profile.LogsDirectory is { } path
                ? ResolvePath(Environment.ExpandEnvironmentVariables(path), baseDirectory)
                : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppIdentity.ProcessName);
            if (demo) logs = Path.Combine(logs, "demo");
            if (preview) logs = Path.Combine(logs, "preview");
            if (profile.LogsDirectory is null) logs = Path.Combine(logs, "logs");
            return (profile, location, logs, demo, preview);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException
            or ArgumentException or InvalidDataException or NotSupportedException)
        {
            throw new InvalidDataException($"Cannot load {location}. {ex.Message}", ex);
        }
    }

    private static string ResolvePath(string path, string baseDirectory) =>
        Path.IsPathRooted(path) ? Path.GetFullPath(path) : Path.GetFullPath(Path.Combine(baseDirectory, path));
}
