namespace OneClickReminder;

internal interface IEventSource : IDisposable
{
    ISet<string> OnlineChannels { get; }
    bool HasUnavailableSources { get; }
    string Status { get; }
    void Start();
}
