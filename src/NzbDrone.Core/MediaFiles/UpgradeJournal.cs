using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NLog;
using NzbDrone.Common;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using IOPath = System.IO.Path;

namespace NzbDrone.Core.MediaFiles
{
    internal sealed partial class UpgradeJournal : IDisposable
    {
        private const string JournalSuffix = ".chaptarr-upgrade-journal";
        private static readonly ConcurrentDictionary<string, byte> ActiveJournals = new(PathEqualityComparer.Instance);
        private static readonly ConcurrentDictionary<string, byte> ActivePaths = new(PathEqualityComparer.Instance);
        private static readonly ConcurrentDictionary<string, string[]> RetainedPaths = new(PathEqualityComparer.Instance);
        private static readonly object LeaseLock = new();
        private static readonly ConcurrentDictionary<string, byte> ReportedJournals = new(PathEqualityComparer.Instance);

        internal static readonly object ImportLock = new();

        private readonly Manifest _manifest;
        private string[] _leasedPaths = Array.Empty<string>();

        private enum Phase
        {
            Preparing,
            Ready,
            Installing,
            Restored,
            Committed
        }

        private sealed record Manifest(Guid Id, IncomingFile[] Incoming, OldFile[] Old, Phase State)
        {
            public string[] LibraryRoots { get; init; }
        }

        internal sealed record IncomingFile(string Source, string Temporary, string Final, bool RemoveSource, long Size, DateTime Modified)
        {
            public UpgradeFileIdentity Identity { get; init; }
            public UpgradeFileIdentity SourceIdentity { get; init; }

            public static IncomingFile Create(string source, string destination, bool removeSource)
            {
                var input = new FileInfo(source);
                var final = CanonicalPath(destination);
                return new IncomingFile(IOPath.GetFullPath(source), ImportStagingPath.Create(final, "incoming"), final,
                    removeSource, input.Length, input.LastWriteTimeUtc) { SourceIdentity = UpgradeFileIdentity.Read(source) };
            }
        }

        internal sealed record OldFile(string Original, string Backup, string RecycleSubfolder)
        {
            public UpgradeFileIdentity Identity { get; init; }
            public TrackedFile Tracked { get; init; }

            public static OldFile Create(string original, string subfolder)
            {
                var path = CanonicalPath(original);
                return new OldFile(path, ImportStagingPath.Create(path, "upgrade"), subfolder);
            }
        }

        internal sealed record TrackedFile(int Id, long Size, DateTime Modified, int EditionId)
        {
            public static TrackedFile From(BookFile file) =>
                file == null ? null : new TrackedFile(file.Id, file.Size, file.Modified, file.EditionId);
        }

        private UpgradeJournal(string path, Manifest manifest)
        {
            Path = path;
            _manifest = manifest;
        }

        public string Path { get; }
        public Guid Id => _manifest.Id;
        public static bool IsJournal(string path) => path.EndsWith(JournalSuffix, StringComparison.Ordinal);

        public static bool IsActive(string path)
        {
            path = CanonicalPath(path);
            return ActivePaths.ContainsKey(path) || RetainedPaths.Values.Any(paths => paths.Contains(path, PathEqualityComparer.Instance));
        }

        public static UpgradeJournal Prepare(IncomingFile[] incoming, OldFile[] old)
        {
            var directory = IOPath.GetDirectoryName(incoming[0].Final);
            foreach (var path in old.Select(file => file.Original).Concat(incoming.Select(file => file.Final)))
            {
                while (!directory.IsParentPath(path) && !PathEqualityComparer.Instance.Equals(directory, IOPath.GetDirectoryName(path)))
                {
                    directory = IOPath.GetDirectoryName(directory)
                        ?? throw new IOException("Upgrade files do not share a library folder.");
                }
            }

            if (PathEqualityComparer.Instance.Equals(directory, IOPath.GetPathRoot(directory)))
            {
                throw new IOException("Upgrade files do not share a library folder.");
            }

            return PrepareInDirectory(incoming, old, directory, null);
        }

        internal static UpgradeJournal PrepareAtRoot(IncomingFile[] incoming, OldFile[] old, string receivingRoot,
            IEnumerable<string> libraryRoots)
        {
            var root = CanonicalDirectory(receivingRoot);
            var roots = libraryRoots.Select(CanonicalDirectory).Distinct(PathEqualityComparer.Instance).ToArray();
            var directory = IOPath.Combine(root, UpgradeRecoveryService.JournalDirectory);
            if (!roots.Contains(root, PathEqualityComparer.Instance) ||
                !root.IsParentPath(incoming[0].Final) || !Directory.Exists(root) ||
                new DirectoryInfo(directory).LinkTarget != null ||
                incoming.Any(file => !roots.Any(candidate => candidate.IsParentPath(file.Final))) ||
                old.Any(file => !roots.Any(candidate => candidate.IsParentPath(file.Original))))
            {
                throw new IOException("Upgrade destinations and replaced files must belong to available registered library roots.");
            }

            return PrepareInDirectory(incoming, old, directory, roots);
        }

        private static UpgradeJournal PrepareInDirectory(IncomingFile[] incoming, OldFile[] old, string directory, string[] roots)
        {
            var id = Guid.NewGuid();
            var pathToJournal = IOPath.Combine(directory, $".{id:N}{JournalSuffix}");
            var journal = new UpgradeJournal(pathToJournal, new Manifest(id, incoming, old.Select(file => file with { Identity = UpgradeFileIdentity.Read(file.Original) }).ToArray(), Phase.Preparing)
                { LibraryRoots = roots });
            if (!journal.TryLease())
            {
                throw new IOException("A file in this upgrade is already in use by another upgrade.");
            }

            try
            {
                var originals = old.Select(file => file.Original).ToHashSet(PathEqualityComparer.Instance);
                var finals = incoming.Select(file => file.Final).ToHashSet(PathEqualityComparer.Instance);
                if (originals.Count != old.Length || finals.Count != incoming.Length ||
                    incoming.Any(file => finals.Contains(CanonicalPath(file.Source)) || originals.Contains(CanonicalPath(file.Source))))
                {
                    throw new IOException("The upgrade has overlapping sources or destinations.");
                }

                foreach (var file in incoming)
                {
                    if (!originals.Contains(file.Final) && EntryExists(file.Final))
                    {
                        throw new IOException($"Upgrade destination '{file.Final}' is occupied.");
                    }
                }

                Directory.CreateDirectory(directory);
                journal.SetPhase(Phase.Preparing);
                return journal;
            }
            catch
            {
                journal.Dispose();
                throw;
            }
        }

        public void Swap()
        {
            foreach (var old in _manifest.Old)
            {
                RequireIdentity(old.Original, old.Identity);
                UpgradeBackupRecovery.RecordOriginalName(old.Original, old.Backup);
                Move(old.Original, old.Backup);
            }

            FlushFileDirectories(_manifest.Old.Select(old => old.Backup));
            SetPhase(Phase.Installing);
            foreach (var file in _manifest.Incoming)
            {
                RequireIdentity(file.Temporary, file.Identity);
                Move(file.Temporary, file.Final);
            }

            FlushFileDirectories(_manifest.Incoming.Select(file => file.Final));
        }

        public void MarkCommitted() => SetPhase(Phase.Committed);

        public bool Finish(Func<Guid, bool> isDatabaseCommitted, Action<Guid> forgetCommit, IRecycleBinProvider recycle, Logger logger,
            Func<string, BookFile> getTrackedFile = null, bool recovering = false)
        {
            try
            {
                var state = ReadManifest(Path).State;
                if (isDatabaseCommitted(Id))
                {
                    if (recovering)
                    {
                        if (_manifest.Old.Any(old => EntryExists(old.Backup)) ||
                            (_manifest.LibraryRoots != null && _manifest.Incoming.Any(file => file.RemoveSource &&
                                _manifest.LibraryRoots.Any(root => root.IsParentPath(file.Source)) && EntryExists(file.Source))))
                        {
                            throw new IOException("Committed upgrade backups or library sources require review. The files were retained.");
                        }

                        DeleteJournal();
                        forgetCommit(Id);
                        return true;
                    }

                    if (state != Phase.Committed)
                    {
                        MarkCommitted();
                    }

                    foreach (var file in _manifest.Incoming.Where(file => file.RemoveSource))
                    {
                        var source = new FileInfo(file.Source);
                        if (source.Exists && source.Length == file.Size && source.LastWriteTimeUtc == file.Modified &&
                            getTrackedFile?.Invoke(file.Source) == null && UpgradeFileIdentity.Read(file.Source) == file.SourceIdentity)
                        {
                            File.Delete(file.Source);
                        }
                    }

                    var allRecycled = true;
                    foreach (var old in _manifest.Old)
                    {
                        try
                        {
                            if (EntryExists(old.Backup))
                            {
                                RequireUntracked(old.Backup, getTrackedFile);
                                RequireIdentity(old.Backup, old.Identity);
                                recycle.DeleteFile(old.Backup, old.RecycleSubfolder);
                            }

                            allRecycled &= !EntryExists(old.Backup);
                            UpgradeBackupRecovery.RemoveOriginalNameIfBackupGone(old.Backup);
                        }
                        catch (Exception ex)
                        {
                            logger.Warn(ex, "Committed upgrade backup '{0}' could not be recycled. It will be retried.", old.Backup);
                            allRecycled = false;
                        }
                    }

                    if (!allRecycled)
                    {
                        RetainedPaths[Path] = _leasedPaths;
                        return false;
                    }

                    DeleteJournal();
                    forgetCommit(Id);
                    return true;
                }
                else
                {
                    RollBack(state, getTrackedFile, recovering);
                }

                DeleteJournal();
                return true;
            }
            catch (Exception ex)
            {
                RetainedPaths[Path] = _leasedPaths;
                WarnRetained(Path, ex, logger);
                return false;
            }
        }

        public static bool Recover(string path, Func<Guid, bool> isDatabaseCommitted, Action<Guid> forgetCommit,
            IRecycleBinProvider recycle, Logger logger, ICollection<string> restoredFiles = null,
            Func<string, BookFile> getTrackedFile = null, IEnumerable<string> libraryRoots = null)
        {
            lock (ImportLock)
            {
                return RecoverUnderLease(path, isDatabaseCommitted, forgetCommit, recycle, logger, restoredFiles, getTrackedFile, libraryRoots);
            }
        }

        private static bool RecoverUnderLease(string path, Func<Guid, bool> isDatabaseCommitted, Action<Guid> forgetCommit,
            IRecycleBinProvider recycle, Logger logger, ICollection<string> restoredFiles, Func<string, BookFile> getTrackedFile,
            IEnumerable<string> libraryRoots)
        {
            path = CanonicalPath(path);
            if (ActiveJournals.ContainsKey(path))
            {
                return false;
            }

            try
            {
                var manifest = ReadManifest(path);
                if (manifest.LibraryRoots != null && (libraryRoots == null ||
                    !manifest.LibraryRoots.All(libraryRoots.Select(CanonicalDirectory).ToHashSet(PathEqualityComparer.Instance).Contains)))
                {
                    throw new IOException("Upgrade journal contains unregistered library roots.");
                }

                using var journal = new UpgradeJournal(path, manifest);
                if (!journal.TryLease())
                {
                    return false;
                }

                var recovered = !File.Exists(path) || journal.Finish(isDatabaseCommitted, forgetCommit, recycle, logger, getTrackedFile, recovering: true);
                foreach (var old in journal._manifest.Old.Where(old => File.Exists(old.Original)))
                {
                    restoredFiles?.Add(old.Original);
                }

                return recovered;
            }
            catch (FileNotFoundException)
            {
                return true;
            }
            catch (Exception ex)
            {
                WarnRetained(path, ex, logger);
                return false;
            }
        }

        internal static void WarnRetained(string path, Exception error, Logger logger)
        {
            if (ReportedJournals.TryAdd(path, 0))
            {
                logger.Warn(error, "Upgrade journal '{0}' needs review. Its files were retained.", path);
            }
        }

        private bool TryLease()
        {
            var paths = _manifest.Old.Select(file => file.Original).Concat(_manifest.Incoming.Select(file => file.Final))
                .Distinct(PathEqualityComparer.Instance).ToArray();
            lock (LeaseLock)
            {
                if (paths.Any(ActivePaths.ContainsKey) || !ActiveJournals.TryAdd(Path, 0))
                {
                    return false;
                }

                _leasedPaths = paths;
                foreach (var path in paths)
                {
                    ActivePaths.TryAdd(path, 0);
                }

                return true;
            }
        }

        public void Dispose()
        {
            lock (LeaseLock)
            {
                if (_leasedPaths.Length == 0)
                {
                    return;
                }

                foreach (var path in _leasedPaths)
                {
                    ActivePaths.TryRemove(path, out _);
                }

                ActiveJournals.TryRemove(Path, out _);
                _leasedPaths = Array.Empty<string>();
            }
        }

    }
}
