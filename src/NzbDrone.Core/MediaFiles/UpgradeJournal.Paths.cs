using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using NzbDrone.Common;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using IOPath = System.IO.Path;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed partial class UpgradeJournal
    {
        internal static string[] AffectedFolders(string path)
        {
            var manifest = ReadManifest(path);
            return manifest.Incoming.Select(file => IOPath.GetDirectoryName(file.Final))
                .Concat(manifest.Old.Select(file => IOPath.GetDirectoryName(file.Original)))
                .Concat(manifest.Incoming.Where(file => file.RemoveSource &&
                    manifest.LibraryRoots?.Any(root => root.IsParentPath(file.Source)) == true)
                    .Select(file => IOPath.GetDirectoryName(file.Source)))
                .Distinct(PathEqualityComparer.Instance).ToArray();
        }

        internal static bool ContainsFilesUnder(string path, string folder) =>
            AffectedFolders(path).Any(directory => folder.PathEquals(directory) || folder.IsParentPath(directory));

        internal static string CanonicalDirectory(string path) => IOPath.GetDirectoryName(CanonicalPath(IOPath.Combine(path, ".scan")));

        internal static string CanonicalPath(string path)
        {
            var absolute = IOPath.GetFullPath(path);
            var root = IOPath.GetPathRoot(absolute);
            var current = root;
            var components = absolute[root.Length..].Split(IOPath.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
            for (var i = 0; i < components.Length; i++)
            {
                current = IOPath.Combine(current, components[i]);
                if (i < components.Length - 1 && Directory.Exists(current))
                {
                    current = new DirectoryInfo(current).ResolveLinkTarget(returnFinalTarget: true)?.FullName ?? current;
                }
            }

            return current;
        }

        private static bool EntryExists(string path) =>
            File.Exists(path) || Directory.Exists(path) || new FileInfo(path).LinkTarget != null;

        private static void Move(string source, string destination)
        {
            if (!NoReplaceRename.TryLinux(source, destination))
            {
                File.Move(source, destination);
            }
        }

        private void SetPhase(Phase phase)
        {
            var temporary = Path + ".tmp";
            File.Delete(temporary);
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(stream, _manifest with { State = phase });
                stream.Flush(flushToDisk: true);
            }

            File.Move(temporary, Path, overwrite: true);
            UpgradeJournalDurability.FlushDirectory(IOPath.GetDirectoryName(Path));
        }

        private void DeleteJournal()
        {
            File.Delete(Path + ".tmp");
            File.Delete(Path);
            RetainedPaths.TryRemove(Path, out _);
            UpgradeJournalDurability.FlushDirectory(IOPath.GetDirectoryName(Path));
        }

        private static void FlushFileDirectories(IEnumerable<string> paths)
        {
            foreach (var folder in paths.Select(IOPath.GetDirectoryName).Distinct(PathEqualityComparer.Instance))
            {
                UpgradeJournalDurability.FlushDirectory(folder);
            }
        }

        private static Manifest ReadManifest(string path)
        {
            using var stream = File.OpenRead(path);
            var manifest = JsonSerializer.Deserialize<Manifest>(stream);
            var directory = IOPath.GetDirectoryName(path);
            var roots = manifest?.LibraryRoots ?? new[] { directory };
            if (manifest == null || $".{manifest.Id:N}{JournalSuffix}" != IOPath.GetFileName(path) ||
                manifest.Incoming == null || manifest.Incoming.Length == 0 || manifest.Old == null || !Enum.IsDefined(manifest.State) ||
                manifest.Incoming.Any(file => file == null || !IsJournalFile(roots, file.Final, file.Temporary, "incoming")) ||
                manifest.Old.Any(file => file == null || !IsJournalFile(roots, file.Original, file.Backup, "upgrade")) ||
                (manifest.LibraryRoots != null && (IOPath.GetFileName(directory) != UpgradeRecoveryService.JournalDirectory ||
                    !roots.Contains(IOPath.GetDirectoryName(directory), PathEqualityComparer.Instance) ||
                    !IOPath.GetDirectoryName(directory).IsParentPath(manifest.Incoming[0].Final))))
            {
                throw new IOException("Invalid upgrade journal.");
            }

            return manifest;
        }

        private static bool IsJournalFile(string[] roots, string original, string staged, string operation)
        {
            if (string.IsNullOrWhiteSpace(original) || string.IsNullOrWhiteSpace(staged))
            {
                return false;
            }

            var marker = $".chaptarr-{operation}~";
            var name = IOPath.GetFileName(staged);
            var index = name.LastIndexOf(marker, StringComparison.Ordinal);
            return original.PathEquals(CanonicalPath(original)) && roots.Any(root => root.IsParentPath(original)) &&
                PathEqualityComparer.Instance.Equals(IOPath.GetDirectoryName(original), IOPath.GetDirectoryName(staged)) &&
                index >= 0 && Guid.TryParseExact(name[(index + marker.Length)..], "N", out _);
        }

    }
}
