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

        public UpgradeScanWalker(IDiskProvider disk, MediaFileRepository media, IRecycleBinProvider recycle, Logger logger, string[] libraryRoots = null)
        {
            _disk = disk;
            _media = media;
            _recycle = recycle;
            _logger = logger;
            _libraryRoots = libraryRoots ?? Array.Empty<string>();
        }

        public IEnumerable<string> Enumerate(string folder, string root, ISet<string> unreadable)
        {
            var stack = new Stack<string>();
            var visited = new HashSet<string>(PathEqualityComparer.Instance);
            var restored = new HashSet<string>(PathEqualityComparer.Instance);
            var recoveringFolders = new HashSet<string>(PathEqualityComparer.Instance);
            var canonicalRoot = CanonicalDirectory(root ?? folder);
            if (!RecoverLibraryJournals(folder, restored) || !RecoverAncestorJournals(folder, restored))
            {
                unreadable.Add(folder);
                yield break;
            }

            stack.Push(Path.GetFullPath(folder));
            while (stack.TryPop(out var current))
            {
                if (recoveringFolders.Any(parent => parent.IsParentPath(current)))
                {
                    continue;
                }

                string[] files;
                string canonical;
                try
                {
                    canonical = CanonicalDirectory(current);
                    var local = Path.GetRelativePath(root ?? folder, current);
                    if (IsLostAndFound(current) || local.Split(Path.DirectorySeparatorChar).Any(IsLostAndFound) ||
                        (!canonical.PathEquals(canonicalRoot) && !canonicalRoot.IsParentPath(canonical)))
                    {
                        unreadable.Add(current);
                        _logger.Warn("Skipping foreign scan folder '{0}'.", current);
                        continue;
                    }

                    if (!visited.Add(canonical))
                    {
                        unreadable.Add(current);
                        continue;
                    }

                    var entries = ReadEntries(current);
                    files = entries.Files;
                    foreach (var child in entries.Directories)
                    {
                        if (!Path.GetFileName(child).StartsWith(".", StringComparison.Ordinal) &&
                            !DiskScanService.ExcludedSubFoldersRegex.IsMatch(folder.GetRelativePath(child) + Path.DirectorySeparatorChar))
                        {
                            stack.Push(child);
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
                var recovered = true;
                foreach (var journal in journals)
                {
                    if (!Recover(journal, restored))
                    {
                        unreadable.Add(current);
                        recovered = false;
                    }
                }

                if (!recovered)
                {
                    recoveringFolders.Add(current);
                    continue;
                }

                // A legacy backup cannot tell us whether its replacement transaction committed.
                foreach (var backup in files.Where(UpgradeBackupRecovery.IsBackup).Where(File.Exists))
                {
                    unreadable.Add(current);
                    _logger.Warn("Retained upgrade backup '{0}'. Review it before removing it.", backup);
                }

                foreach (var file in files.Concat(restored
                    .Where(file => canonical.PathEquals(Path.GetDirectoryName(file)))
                    .Select(file => Path.Combine(current, Path.GetFileName(file)))).Distinct(PathEqualityComparer.Instance))
                {
                    if (journals.Length == 0 || File.Exists(file))
                    {
                        yield return file;
                    }
                }
            }
        }

        private bool RecoverLibraryJournals(string folder, ISet<string> restored)
        {
            var canonical = CanonicalDirectory(folder);
            return _libraryRoots.SelectMany(root => UpgradeRecoveryService.JournalsIn(Path.Combine(root, UpgradeRecoveryService.JournalDirectory)))
                .Where(journal => UpgradeJournal.ContainsFilesUnder(journal, canonical))
                .ToArray().All(journal => Recover(journal, restored));
        }

        private bool RecoverAncestorJournals(string folder, ISet<string> restored)
        {
            if (_disk is not DiskProviderBase)
            {
                return true;
            }

            var canonical = CanonicalDirectory(folder);
            for (var parent = Directory.GetParent(canonical); parent != null; parent = parent.Parent)
            {
                try
                {
                    foreach (var journal in parent.EnumerateFiles(".*.chaptarr-upgrade-journal"))
                    {
                        if (UpgradeJournal.ContainsFilesUnder(journal.FullName, canonical) && !Recover(journal.FullName, restored))
                        {
                            return false;
                        }
                    }
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
                {
                    // A parent can permit lookup by name without allowing its directory listing.
                    _logger.Debug(ex, "Cannot look for upgrade journals in ancestor '{0}'.", parent.FullName);
                }
            }

            return true;
        }

        private bool Recover(string journal, ISet<string> restored) =>
            UpgradeJournal.Recover(journal, id => _media?.HasUpgradeCommit(id) == true,
                id => _media?.ClearUpgradeCommit(id), _recycle, _logger, restored, path => _media?.GetTrackedUpgradeFile(path), _libraryRoots);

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

        private static string CanonicalDirectory(string path) =>
            Path.GetDirectoryName(UpgradeJournal.CanonicalPath(Path.Combine(path, ".scan")));
    }
}
