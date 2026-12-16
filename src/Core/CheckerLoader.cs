#if NETCOREAPP
using System.Runtime.Loader;
#else
using System.Reflection;
#endif

namespace OneClickReminder;

public interface ITaskChecker
{
    // Return only after positive evidence. Throw on failure and honor cancellation.
    Task VerifyAsync(TaskDefinition task, MachineEvent fault,
        IAsyncEnumerable<MachineEvent> events, CancellationToken cancellation);
}

internal static class CheckerLoader
{
    public static void Bind(TaskDefinition task, string directory, Action<string> report)
    {
        var name = task.Checker;
        if (string.IsNullOrWhiteSpace(name))
            return;

        try
        {
            if (name!.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || name is "." or "..")
                throw new InvalidDataException("Use a checker filename inside the tasks folder.");

            string file = name.EndsWith(".dll", StringComparison.OrdinalIgnoreCase) ? name : name + ".dll";
            string path = Path.GetFullPath(Path.Combine(directory, file));
            try
            {
                File.GetAttributes(path);
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                report($"Missing {file}. Using manual confirmation.");
                return;
            }
#if NETCOREAPP
            var assembly = AssemblyLoadContext.Default.LoadFromAssemblyPath(path);
#else
            var assembly = Assembly.LoadFrom(path);
#endif
            var types = assembly.GetExportedTypes().Where(type => type.IsClass && !type.IsAbstract &&
                typeof(ITaskChecker).IsAssignableFrom(type)).ToArray();
            if (types.Length != 1 || types[0].GetConstructor(Type.EmptyTypes) is null)
                throw new InvalidDataException("Expected one public checker with a parameterless constructor.");
            task.CheckerType = types[0];
        }
        catch (Exception ex)
        {
            // A present but broken plugin must never silently turn into a manual task.
            task.LoadError = $"Cannot load {name}: {ex.Message}";
            report(task.LoadError);
        }
    }
}
