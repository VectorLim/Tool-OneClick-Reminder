using System.Globalization;
using System.Text;

namespace OneClickReminder;

internal sealed class DailyLogger(string directory, string source, TimeProvider? clock = null)
{
    private static readonly UTF8Encoding Utf8NoBom = new(encoderShouldEmitUTF8Identifier: false);
    private readonly TimeProvider _clock = clock ?? TimeProvider.System;

    public string DirectoryPath => directory;

    public string GetLogFilePath(DateTimeOffset timestamp) =>
        Path.Combine(directory, $"oneclick-reminder-{timestamp:yyyy-MM-dd}.log");

    public void Info(string message) => Write("INFO", message);
    public void Warn(string message) => Write("WARN", message);
    public void Error(string message) => Write("ERROR", message);

    public bool TryWrite(string level, string message, out string? error)
    {
        try
        {
            Write(level, message);
            error = null;
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            error = ex.Message;
            return false;
        }
    }

    public void Write(string level, string message) => Write(level, message, _clock.GetLocalNow());

    public void Write(string level, string message, DateTimeOffset now)
    {
        string path = GetLogFilePath(now);
        byte[] bytes = Utf8NoBom.GetBytes(FormatLine(now, level, source, message));

        Directory.CreateDirectory(directory);
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                using var stream = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.Read);
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush(flushToDisk: true);
                return;
            }
            catch (IOException) when (attempt < 5)
            {
                Thread.Sleep(25 * (attempt + 1));
            }
        }
    }

    private static string FormatLine(DateTimeOffset timestamp, string level, string source, string message)
    {
        string sanitized = message.Replace("\r\n", " ").Replace('\r', ' ').Replace('\n', ' ');
        return $"[{timestamp.ToString("yyyy-MM-dd HH:mm:ss.fff zzz", CultureInfo.InvariantCulture)}] [{level}] [{source}] {sanitized}{Environment.NewLine}";
    }
}
