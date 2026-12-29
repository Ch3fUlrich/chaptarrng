using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using NLog;
using NzbDrone.Common;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    internal sealed class UpgradeScanWalker
    {
        private readonly IDiskProvider _disk;
        private readonly MediaFileRepository _media;
        private readonly IRecycleBinProvider _recycle;
        private readonly Logger _logger;
        private readonly string[] _libraryRoots;
        private readonly bool _recover;

        public UpgradeScanWalker(IDiskProvider disk, MediaFileRepository media, IRecycleBinProvider recycle, Logger logger, string[] libraryRoots = null, bool recover = true)
        {
            _recover = recover;
            _disk = disk;
            _media = media;
            _recycle = recycle;
            _logger = logger;
            _libraryRoots = libraryRoots ?? Array.Empty<string>();
        }

        public IEnumerable<string> Enumerate(string folder, string root, ISet<string> unreadable, ISet<string> retained = null)
        {
            var stack = new Stack<(string Path, Ancestor Ancestors)>();
            var restored = new HashSet<string>(PathEqualityComparer.Instance);
            var held = new HashSet<string>(PathEqualityComparer.Instance);
            retained ??= unreadable;
            var canonical = UpgradeJournal.CanonicalDirectory(folder);
            InspectAncestorJournals(canonical, restored, held);
            stack.Push((Path.GetFullPath(folder), null));

            while (stack.TryPop(out var entry))
            {
                var (current, ancestors) = entry;
                string[] files;
                try
                {
                    canonical = UpgradeJournal.CanonicalDirectory(current);
                    var local = Path.GetRelativePath(root ?? folder, current);
                    if (IsLostAndFound(current) || local.Split(Path.DirectorySeparatorChar).Any(IsLostAndFound) ||
                        HasAncestor(ancestors, canonical))
                    {
                        unreadable.Add(current);
                        continue;
                    }

                    var entries = ReadEntries(current);
                    files = entries.Files;
                    var parent = new Ancestor(canonical, ancestors);
                    foreach (var child in entries.Directories)
                    {
                        if (!Path.GetFileName(child).StartsWith(".", StringComparison.Ordinal) &&
                            !DiskScanService.ExcludedSubFoldersRegex.IsMatch(folder.GetRelativePath(child) + Path.DirectorySeparatorChar))
                        {
                            stack.Push((child, parent));
                        }
                    }
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    unreadable.Add(current);
                    _logger.Warn(ex, "Skipping unreadable scan folder '{0}'. Its tracked files were retained.", current);
                    continue;
                }

                var journals = files.Where(UpgradeJournal.IsJournal).ToArray();
                foreach (var journal in journals)
                {
                    InspectJournal(journal, canonical, restored, held);
                }

                if (held.Contains(canonical))
                {
                    retained.Add(current);
                    continue;
                }

                // A legacy backup cannot tell us whether its replacement transaction committed.
                foreach (var backup in files.Where(UpgradeBackupRecovery.IsBackup).Where(File.Exists))
                {
                    retained.Add(current);
                    _logger.Warn("Retained upgrade backup '{0}'. Review it before removing it.", backup);
                }

                foreach (var file in files.Concat(restored
                    .Where(file => canonical.PathEquals(Path.GetDirectoryName(file)))
                    .Select(file => Path.Combine(current, Path.GetFileName(file)))).Distinct(PathEqualityComparer.Instance))
                {
                    if (!Path.GetFileName(file).StartsWith("._", StringComparison.Ordinal) &&
                        !UpgradeJournal.IsJournal(file) && (journals.Length == 0 || File.Exists(file)))
                    {
                        yield return file;
                    }
                }
            }

            // Valid pending journals can reference tracked files whose entire directory is absent.
            foreach (var directory in held.Where(directory => UpgradeJournal.CanonicalDirectory(folder).IsParentPath(directory)))
            {
                var relative = Path.GetRelativePath(UpgradeJournal.CanonicalDirectory(folder), directory);
                retained.Add(Path.Combine(folder, relative));
            }
        }

        private void InspectAncestorJournals(string folder, ISet<string> restored, ISet<string> retained)
        {
            foreach (var root in _libraryRoots)
            {
                InspectJournalsIn(Path.Combine(root, UpgradeRecoveryService.JournalDirectory), folder, restored, retained);
            }

            if (_disk is DiskProviderBase)
            {
                for (var parent = Directory.GetParent(folder); parent != null; parent = parent.Parent)
                {
                    InspectJournalsIn(parent.FullName, folder, restored, retained);
                }
            }
        }

        private void InspectJournalsIn(string directory, string folder, ISet<string> restored, ISet<string> retained)
        {
            try
            {
                foreach (var path in UpgradeRecoveryService.JournalsIn(directory))
                {
                    InspectJournal(path, folder, restored, retained);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _logger.Debug(ex, "Cannot enumerate upgrade journals in '{0}'.", directory);
            }
        }

        private void InspectJournal(string path, string folder, ISet<string> restored, ISet<string> retained)
        {
            lock (UpgradeJournal.ImportLock)
            {
                try
                {
                    var affected = UpgradeJournal.AffectedFolders(path);
                    if ((folder.PathEquals(Path.GetDirectoryName(path)) ||
                         affected.Any(directory => folder.PathEquals(directory) || folder.IsParentPath(directory))) &&
                        (!_recover || !UpgradeJournal.Recover(path, id => _media?.HasUpgradeCommit(id) == true, id => _media?.ClearUpgradeCommit(id),
                            _recycle, _logger, restored, file => _media?.GetTrackedUpgradeFile(file), _libraryRoots)))
                    {
                        retained.UnionWith(affected);
                    }
                }
                catch (FileNotFoundException)
                {
                    // An import can finish while the scanner is getting to the journal it observed.
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
                {
                    var directory = Path.GetDirectoryName(path);
                    retained.Add(UpgradeJournal.CanonicalDirectory(directory));
                    UpgradeJournal.WarnRetained(UpgradeJournal.CanonicalPath(path), ex, _logger);
                }
            }
        }

        private (string[] Files, string[] Directories) ReadEntries(string path)
        {
            if (_disk is DiskProviderBase)
            {
                var entries = _disk.GetDirectoryInfo(path).EnumerateFileSystemInfos("*", new EnumerationOptions
                    { AttributesToSkip = 0, IgnoreInaccessible = false }).ToArray();
                return (entries.Where(entry => (entry.Attributes & FileAttributes.Directory) == 0).Select(entry => entry.FullName).ToArray(),
                    entries.Where(entry => (entry.Attributes & FileAttributes.Directory) != 0).Select(entry => entry.FullName).ToArray());
            }

            return (_disk.GetFiles(path, false)?.ToArray() ?? Array.Empty<string>(),
                _disk.GetDirectories(path)?.ToArray() ?? Array.Empty<string>());
        }

        private static bool IsLostAndFound(string path) =>
            string.Equals(Path.GetFileName(path), "lost+found", StringComparison.OrdinalIgnoreCase);

        private sealed record Ancestor(string Path, Ancestor Parent);

        private static bool HasAncestor(Ancestor ancestor, string path)
        {
            for (; ancestor != null; ancestor = ancestor.Parent)
            {
                if (path.PathEquals(ancestor.Path))
                {
                    return true;
                }
            }

            return false;
        }
    }
}
