using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading;
using NLog;
using NzbDrone.Core.Configuration;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Lifecycle;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.RootFolders;

namespace NzbDrone.Core.MediaFiles
{
    public sealed class UpgradeRecoveryService : IHandle<ApplicationStartedEvent>
    {
        internal const string JournalDirectory = ".chaptarr-upgrades";

        private readonly IConfigService _libraryChangesConfig;
        private readonly IRootFolderService _roots;
        private readonly IMediaFileService _media;
        private readonly IRecycleBinProvider _recycle;
        private readonly Logger _logger;

        public UpgradeRecoveryService(IRootFolderService roots, IMediaFileService media, IRecycleBinProvider recycle, Logger logger, IConfigService libraryChangesConfig = null)
        {
            _libraryChangesConfig = libraryChangesConfig;
            _roots = roots;
            _media = media;
            _recycle = recycle;
            _logger = logger;
        }

        public void Handle(ApplicationStartedEvent message)
        {
            if (_libraryChangesConfig?.AllowReplacingAndMovingLibraryFiles != true)
            {
                return;
            }

            lock (UpgradeJournal.ImportLock)
            {
                var roots = _roots.All().Select(root => root.Path).ToArray();
                foreach (var root in roots)
                {
                    try
                    {
                        var journals = JournalsIn(Path.Combine(root, JournalDirectory));
                        if (Directory.Exists(root) && Directory.EnumerateFileSystemEntries(root).Take(256).Count() < 256)
                        {
                            journals = journals.Concat(JournalsIn(root));
                        }

                        foreach (var journal in journals)
                        {
                            Recover(journal, _media, _recycle, _logger, roots);
                        }
                    }
                    catch (Exception ex)
                    {
                        _logger.Warn(ex, "Could not check pending upgrades in library root '{0}'.", root);
                    }
                }
            }
        }

        internal IDisposable AcquireForImport(IEnumerable<string> paths)
        {
            if (_libraryChangesConfig?.AllowReplacingAndMovingLibraryFiles != true)
            {
                RequireRecovered(paths, _roots, _media, _recycle, _logger, recover: false);
                return null;
            }

            Monitor.Enter(UpgradeJournal.ImportLock);
            try
            {
                RequireRecovered(paths, _roots, _media, _recycle, _logger);
                return new ImportLease();
            }
            catch
            {
                Monitor.Exit(UpgradeJournal.ImportLock);
                throw;
            }
        }

        private sealed class ImportLease : IDisposable
        {
            public void Dispose() => Monitor.Exit(UpgradeJournal.ImportLock);
        }

        internal static void RequireRecovered(IEnumerable<string> paths, IRootFolderService roots,
            IMediaFileService media, IRecycleBinProvider recycle, Logger logger, bool recover = true)
        {
            var libraryRoots = (roots?.All() ?? new List<RootFolder>()).Select(root => root.Path).ToArray();
            var targetFolders = paths.Where(path => !string.IsNullOrWhiteSpace(path))
                .Select(path => Path.GetDirectoryName(UpgradeJournal.CanonicalPath(path))).Where(folder => folder != null)
                .ToHashSet(PathEqualityComparer.Instance);
            var folders = new HashSet<string>(PathEqualityComparer.Instance);
            var journals = new HashSet<string>(PathEqualityComparer.Instance);
            foreach (var target in targetFolders)
            {
                var limit = libraryRoots.Where(root => root.PathEquals(target) || root.IsParentPath(target))
                    .OrderByDescending(root => root.Length).FirstOrDefault();
                for (var folder = target; folder != null && Path.GetDirectoryName(folder) != null && folders.Add(folder);
                     folder = folder.PathEquals(limit) ? null : Path.GetDirectoryName(folder))
                {
                    journals.UnionWith(JournalsIn(folder));
                }
            }

            // A journal stored on another shelf can name an original on this shelf.
            foreach (var root in libraryRoots)
            {
                journals.UnionWith(JournalsIn(Path.Combine(root, JournalDirectory)));
            }

            string blocked = null;
            foreach (var journal in journals)
            {
                string[] affected;
                try
                {
                    affected = UpgradeJournal.AffectedFolders(journal);
                }
                catch (FileNotFoundException)
                {
                    continue;
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
                {
                    UpgradeJournal.WarnRetained(journal, ex, logger);
                    if (targetFolders.Contains(Path.GetDirectoryName(journal)))
                    {
                        blocked ??= journal;
                    }

                    continue;
                }

                if (affected.Any(targetFolders.Contains) && (!recover || !Recover(journal, media, recycle, logger, libraryRoots)))
                {
                    blocked ??= journal;
                }
            }

            if (blocked != null)
            {
                throw new IOException($"Import held for pending upgrade journal '{blocked}'. Review the retained files before retrying.");
            }
        }

        internal static IEnumerable<string> JournalsIn(string directory)
        {
            try
            {
                return Directory.GetFiles(directory, ".*.chaptarr-upgrade-journal");
            }
            catch (DirectoryNotFoundException)
            {
                return Array.Empty<string>();
            }
        }

        private static bool Recover(string path, IMediaFileService media, IRecycleBinProvider recycle, Logger logger, string[] roots) =>
            UpgradeJournal.Recover(path, id => (media as MediaFileService)?.HasUpgradeCommit(id) == true,
                id => (media as MediaFileService)?.ClearUpgradeCommit(id), recycle, logger, getTrackedFile: file => GetTrackedFile(media, file), libraryRoots: roots);

        internal static BookFile GetTrackedFile(IMediaFileService media, string path) =>
            media is MediaFileService concrete ? concrete.GetTrackedUpgradeFile(path) : media.GetFileWithPath(path);
    }
}
