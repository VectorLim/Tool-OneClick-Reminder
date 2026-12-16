using OneClickReminder;

public sealed class WindowsEventChecker : ITaskChecker
{
    public async Task VerifyAsync(TaskDefinition task, MachineEvent fault,
        IAsyncEnumerable<MachineEvent> events, CancellationToken cancellation)
    {
        var completion = task.Completion ?? throw new InvalidDataException("Missing completion signature.");
        MachineEvent? detected = task.Detection is null ? fault : null;
        await foreach (var occurrence in events.WithCancellation(cancellation))
        {
            if (detected is null && task.Detection!.Matches(occurrence))
                detected = occurrence;
            else if (detected is not null && occurrence.Follows(detected) && completion.Matches(occurrence))
                return;
        }
        throw new InvalidOperationException("The event stream ended before verification.");
    }
}
