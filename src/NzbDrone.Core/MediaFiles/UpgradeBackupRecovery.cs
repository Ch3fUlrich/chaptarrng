using System;
using System.IO;
using System.Text;

namespace NzbDrone.Core.MediaFiles
{
    internal static class UpgradeBackupRecovery
    {
        private const string Marker = ".chaptarr-upgrade~";
        public static bool IsActive(string original) => UpgradeJournal.IsActive(original);

        public static bool IsBackup(string path)
        {
            var name = Path.GetFileName(path);
            var marker = name.LastIndexOf(Marker, StringComparison.Ordinal);
            return marker > 0 && Guid.TryParseExact(name[(marker + Marker.Length)..], "N", out _);
        }

        public static void RecordOriginalName(string original, string backup)
        {
            var originalName = Path.GetFileName(original);
            var backupName = Path.GetFileName(backup);
            if (backupName[..backupName.LastIndexOf(Marker, StringComparison.Ordinal)] != originalName)
            {
                using var stream = new FileStream(GetNameSidecar(backup), FileMode.CreateNew, FileAccess.Write);
                using var writer = new StreamWriter(stream);
                writer.Write(originalName);
                writer.Flush();
                stream.Flush(flushToDisk: true);
            }
        }

        public static void RemoveOriginalNameIfBackupGone(string backup)
        {
            if (!File.Exists(backup))
            {
                RemoveNameSidecar(backup);
            }
        }

        public static string OriginalName(string backup)
        {
            var name = Path.GetFileName(backup);
            var markerIndex = name.LastIndexOf(Marker, StringComparison.Ordinal);
            if (markerIndex <= 0 || !Guid.TryParseExact(name[(markerIndex + Marker.Length)..], "N", out _))
            {
                return null;
            }

            var sidecar = GetNameSidecar(backup);
            if (File.Exists(sidecar))
            {
                var stored = File.ReadAllText(sidecar);
                return !string.IsNullOrWhiteSpace(stored) && stored != "." && stored != ".." &&
                    Path.GetFileName(stored) == stored ? stored : null;
            }

            var original = name[..markerIndex];
            var nameLength = OperatingSystem.IsWindows() ? name.Length : Encoding.UTF8.GetByteCount(name);
            // Older builds could truncate the extension and had no way to record the full name.
            return nameLength >= 252 && !MediaFileExtensions.AllExtensions.Contains(Path.GetExtension(original).ToLowerInvariant())
                ? null
                : original;
        }

        private static string GetNameSidecar(string backup) =>
            Path.Combine(Path.GetDirectoryName(backup) ?? "", $".{backup[^32..]}.chaptarr-upgrade-name");

        private static void RemoveNameSidecar(string backup)
        {
            try
            {
                File.Delete(GetNameSidecar(backup));
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // An orphaned name sidecar does not prevent recovery or change the actual file.
            }
        }
    }
}
