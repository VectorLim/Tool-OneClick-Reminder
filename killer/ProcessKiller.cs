using System.ComponentModel;
using System.Diagnostics;

namespace OneClickReminder.Killer;

public readonly record struct KillResult(int Found, int Killed, int Failed);

public sealed class TargetProcess(int id, Action kill, Action? dispose = null) : IDisposable
{
    public int Id { get; } = id;
    public void Kill() => kill();
    public void Dispose() => dispose?.Invoke();
}

public static class ProcessKiller
{
    public static KillResult KillAll(
        Action<string, string> log,
        Func<IEnumerable<TargetProcess>>? findProcesses = null,
        string? caller = null)
    {
        string actor = caller ?? $"{Environment.UserName}@{Environment.MachineName}";
        var targets = (findProcesses ?? FindReminderProcesses)().ToList();
        if (targets.Count == 0)
        {
            log("INFO", $"Kill requested by {actor}; no {AppIdentity.ProcessName} process running.");
            return new KillResult(0, 0, 0);
        }

        int killed = 0;
        int failed = 0;
        foreach (var target in targets)
        {
            using (target)
            {
                try
                {
                    target.Kill();
                    killed++;
                    log("WARN", $"Killed {AppIdentity.ProcessName} (PID {target.Id}) requested by {actor}.");
                }
                catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or UnauthorizedAccessException)
                {
                    failed++;
                    log("ERROR", $"Failed to kill {AppIdentity.ProcessName} (PID {target.Id}) requested by {actor}: {ex.Message}");
                }
            }
        }

        return new KillResult(targets.Count, killed, failed);
    }

    private static IEnumerable<TargetProcess> FindReminderProcesses()
    {
        using var current = Process.GetCurrentProcess();
        int currentPid = current.Id;
        foreach (var process in Process.GetProcessesByName(AppIdentity.ProcessName))
        {
            if (process.Id == currentPid)
            {
                process.Dispose();
                continue;
            }

            yield return new TargetProcess(
                process.Id,
                () =>
                {
                    if (!process.HasExited)
                    {
#if NETCOREAPP3_0_OR_GREATER
                        process.Kill(entireProcessTree: true);
#else
                        process.Kill();
#endif
                        process.WaitForExit(3000);
                    }
                },
                process.Dispose);
        }
    }
}
