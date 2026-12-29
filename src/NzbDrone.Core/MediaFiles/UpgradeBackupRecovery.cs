using System;
using System.Collections.Concurrent;
using System.IO;
using System.Text;
using NLog;
using NzbDrone.Common;

namespace NzbDrone.Core.MediaFiles
{
    internal static class UpgradeBackupRecovery
    {
        private const string Marker = ".chaptarr-upgrade~";
        private static readonly ConcurrentDictionary<string, string> Active = new(PathEqualityComparer.Instance);

        public static string Stage(string original)
        {
            var backup = ImportStagingPath.Create(original, "upgrade");
            if (!Active.TryAdd(original, backup))
            {
                throw new IOException($"An upgrade is already staging '{original}'.");
            }

            try
            {
                var originalName = Path.GetFileName(original);
                var backupName = Path.GetFileName(backup);
                if (backupName[..backupName.LastIndexOf(Marker, StringComparison.Ordinal)] != originalName)
                {
                    File.WriteAllText(GetNameSidecar(backup), originalName);
                }

                File.Move(original, backup);
                return backup;
            }
            catch
            {
                Finish(original, backup);
                throw;
            }
        }

        public static bool IsActive(string original) => Active.ContainsKey(original) || UpgradeJournal.IsActive(original);

        public static void Finish(string original, string backup)
        {
            Active.TryRemove(original, out _);
            if (!File.Exists(backup))
            {
                RemoveNameSidecar(backup);
            }
        }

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

        public static bool RestoreBeforeScan(string folder, Logger logger)
        {
            if (!Directory.Exists(folder))
            {
                return true;
            }

            var cleanupSafe = true;
            try
            {
                var options = new EnumerationOptions
                {
                    RecurseSubdirectories = true,
                    IgnoreInaccessible = false,
                    AttributesToSkip = FileAttributes.ReparsePoint
                };
                foreach (var backup in Directory.EnumerateFiles(folder, "*" + Marker + "*", options))
                {
                    cleanupSafe &= RestoreFile(backup, logger);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                logger.Warn(ex, "Unable to check upgrade backups under '{0}'. Scan cleanup is deferred.", folder);
                return false;
            }

            return cleanupSafe;
        }

        private static bool RestoreFile(string backup, Logger logger)
        {
            var name = OriginalName(backup);
            if (name == null)
            {
                logger.Warn("Could not recover the original name of upgrade backup '{0}'.", backup);
                return false;
            }

            var original = Path.Combine(Path.GetDirectoryName(backup), name);
            if (IsActive(original))
            {
                return false;
            }

            if (File.Exists(original) || Directory.Exists(original))
            {
                logger.Warn("Upgrade backup '{0}' was retained because its original path '{1}' is occupied.", backup, original);
                return File.Exists(original);
            }

            try
            {
                File.Move(backup, original);
                RemoveNameSidecar(backup);
                logger.Info("Restored interrupted upgrade backup to '{0}'.", original);
                return true;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                logger.Warn(ex, "Could not restore upgrade backup '{0}' to '{1}'.", backup, original);
                return false;
            }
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
