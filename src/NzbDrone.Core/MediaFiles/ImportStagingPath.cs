using System;
using System.IO;
using System.Text;

namespace NzbDrone.Core.MediaFiles
{
    internal static class ImportStagingPath
    {
        // Keep the original name where possible so a retained backup is recognizable.
        // Preserved filenames and existing library files can already use all 255 bytes.
        public static string Create(string originalPath, string operation)
        {
            var suffix = $".chaptarr-{operation}~{Guid.NewGuid():N}";
            var name = Path.GetFileName(originalPath);
            var budget = 255 - suffix.Length;
            var length = 0;
            foreach (var rune in name.EnumerateRunes())
            {
                budget -= OperatingSystem.IsWindows() ? rune.Utf16SequenceLength : rune.Utf8SequenceLength;
                if (budget < 0)
                {
                    break;
                }

                length += rune.Utf16SequenceLength;
            }

            return Path.Combine(Path.GetDirectoryName(originalPath) ?? string.Empty, name[..length] + suffix);
        }
    }
}
