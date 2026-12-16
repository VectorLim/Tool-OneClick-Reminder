using System.Net;
using System.Text.RegularExpressions;

namespace OneClickReminder;

internal static partial class ReminderText
{
#if NET7_0_OR_GREATER
    [GeneratedRegex(@"<(/?)(b|strong|i|em|u)\s*>|<br\s*/?\s*>", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex FormattingTags();
#else
    private static readonly Regex FormattingTagsRegex = new(
        @"<(/?)(b|strong|i|em|u)\s*>|<br\s*/?\s*>",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);
    private static Regex FormattingTags() => FormattingTagsRegex;
#endif

    public static IEnumerable<(string Text, FontStyle Style)> Runs(string input)
    {
        int offset = 0, bold = 0, italic = 0, underline = 0;
        FontStyle style = FontStyle.Regular;
        foreach (Match tag in FormattingTags().Matches(input))
        {
            if (tag.Index > offset)
                yield return (WebUtility.HtmlDecode(input[offset..tag.Index]), style);
            int delta = tag.Groups[1].Value == "/" ? -1 : 1;
            switch (tag.Groups[2].Value.ToLowerInvariant())
            {
                case "b": case "strong": bold = Math.Max(0, bold + delta); break;
                case "i": case "em": italic = Math.Max(0, italic + delta); break;
                case "u": underline = Math.Max(0, underline + delta); break;
                default: yield return ("\n", style); break;
            }
            style = (bold > 0 ? FontStyle.Bold : 0) | (italic > 0 ? FontStyle.Italic : 0) |
                (underline > 0 ? FontStyle.Underline : 0);
            offset = tag.Index + tag.Length;
        }
        if (offset < input.Length)
            yield return (WebUtility.HtmlDecode(input[offset..]), style);
    }

    public static string Plain(string input) => string.Concat(Runs(input).Select(run => run.Text));
}
