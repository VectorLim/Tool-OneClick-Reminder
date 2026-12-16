using OneClickReminder;
using OneClickReminder.Killer;

string logs;
try { logs = AppSettings.Load<AppSettings>(AppContext.BaseDirectory, []).Logs; }
catch (InvalidDataException ex)
{
    MessageBox.Show(ex.Message, AppIdentity.KillerProcessName);
    return 1;
}
var logger = new DailyLogger(logs, AppIdentity.KillerProcessName);
var result = ProcessKiller.KillAll((level, message) => logger.TryWrite(level, message, out _));
return result.Failed == 0 ? 0 : 1;
