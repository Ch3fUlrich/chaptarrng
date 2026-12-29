using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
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
        private static readonly object LeaseLock = new();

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

        private sealed record Manifest(Guid Id, IncomingFile[] Incoming, OldFile[] Old, Phase State);

        internal sealed record IncomingFile(string Source, string Temporary, string Final, bool RemoveSource, long Size, DateTime Modified)
        {
            public static IncomingFile Create(string source, string destination, bool removeSource)
            {
                var input = new FileInfo(source);
                var final = CanonicalPath(destination);
                return new IncomingFile(IOPath.GetFullPath(source), ImportStagingPath.Create(final, "incoming"), final,
                    removeSource, input.Length, input.LastWriteTimeUtc);
            }
        }

        internal sealed record OldFile(string Original, string Backup, string RecycleSubfolder)
        {
            public static OldFile Create(string original, string subfolder)
            {
                var path = CanonicalPath(original);
                return new OldFile(path, ImportStagingPath.Create(path, "upgrade"), subfolder);
            }
        }

        private UpgradeJournal(string path, Manifest manifest)
        {
            Path = path;
            _manifest = manifest;
        }

        public string Path { get; }
        public Guid Id => _manifest.Id;
        public static bool IsJournal(string path) => path.EndsWith(JournalSuffix, StringComparison.Ordinal);

        public static bool IsActive(string path) => ActivePaths.ContainsKey(CanonicalPath(path));

        public static UpgradeJournal Prepare(IncomingFile[] incoming, OldFile[] old)
        {
            var id = Guid.NewGuid();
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

            var pathToJournal = IOPath.Combine(directory, $".{id:N}{JournalSuffix}");
            var journal = new UpgradeJournal(pathToJournal, new Manifest(id, incoming, old, Phase.Preparing));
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

        public void Seal()
        {
            foreach (var file in _manifest.Incoming)
            {
                if (file.Size <= 0 || new FileInfo(file.Temporary).Length != file.Size)
                {
                    throw new IOException($"Incomplete upgrade transfer from '{file.Source}' to '{file.Temporary}'.");
                }

                using var handle = File.OpenHandle(file.Temporary, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                RandomAccess.FlushToDisk(handle);
            }

            FlushFileDirectories(_manifest.Incoming.Select(file => file.Temporary));
            SetPhase(Phase.Ready);
        }

        public void Swap()
        {
            foreach (var old in _manifest.Old)
            {
                UpgradeBackupRecovery.RecordOriginalName(old.Original, old.Backup);
                Move(old.Original, old.Backup);
            }

            FlushFileDirectories(_manifest.Old.Select(old => old.Backup));
            SetPhase(Phase.Installing);
            foreach (var file in _manifest.Incoming)
            {
                Move(file.Temporary, file.Final);
            }

            FlushFileDirectories(_manifest.Incoming.Select(file => file.Final));
        }

        public void MarkCommitted() => SetPhase(Phase.Committed);

        public bool Finish(Func<Guid, bool> isDatabaseCommitted, Action<Guid> forgetCommit, IRecycleBinProvider recycle, Logger logger)
        {
            try
            {
                var state = ReadManifest(Path).State;
                if (isDatabaseCommitted(Id))
                {
                    if (state != Phase.Committed)
                    {
                        MarkCommitted();
                    }

                    foreach (var file in _manifest.Incoming.Where(file => file.RemoveSource))
                    {
                        var source = new FileInfo(file.Source);
                        if (source.Exists && source.Length == file.Size && source.LastWriteTimeUtc == file.Modified)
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
                        return false;
                    }

                    DeleteJournal();
                    forgetCommit(Id);
                    return true;
                }
                else
                {
                    if (state == Phase.Committed)
                    {
                        throw new IOException("The committed upgrade has no matching database transaction.");
                    }

                    if (state == Phase.Installing)
                    {
                        foreach (var file in _manifest.Incoming)
                        {
                            if (!EntryExists(file.Temporary) && EntryExists(file.Final))
                            {
                                Move(file.Final, file.Temporary);
                            }
                        }
                    }

                    if (state is Phase.Ready or Phase.Installing)
                    {
                        foreach (var old in _manifest.Old)
                        {
                            if (EntryExists(old.Backup))
                            {
                                Move(old.Backup, old.Original);
                            }

                            UpgradeBackupRecovery.RemoveOriginalNameIfBackupGone(old.Backup);
                        }

                        FlushFileDirectories(_manifest.Old.Select(old => old.Original).Concat(_manifest.Incoming.Select(file => file.Final)));
                        SetPhase(Phase.Restored);
                    }

                    foreach (var file in _manifest.Incoming)
                    {
                        File.Delete(file.Temporary);
                    }
                }

                DeleteJournal();
                return true;
            }
            catch (Exception ex)
            {
                logger.Warn(ex, "Upgrade journal '{0}' needs recovery. Its files were retained.", Path);
                return false;
            }
        }

        public static bool Recover(string path, Func<Guid, bool> isDatabaseCommitted, Action<Guid> forgetCommit,
            IRecycleBinProvider recycle, Logger logger, ICollection<string> restoredFiles = null)
        {
            path = CanonicalPath(path);
            if (ActiveJournals.ContainsKey(path))
            {
                return false;
            }

            try
            {
                using var journal = new UpgradeJournal(path, ReadManifest(path));
                if (!journal.TryLease())
                {
                    return false;
                }

                var recovered = !File.Exists(path) || journal.Finish(isDatabaseCommitted, forgetCommit, recycle, logger);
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
                logger.Warn(ex, "Cannot recover upgrade journal '{0}'. The files were retained.", path);
                return false;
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
            if (manifest == null || $".{manifest.Id:N}{JournalSuffix}" != IOPath.GetFileName(path) ||
                manifest.Incoming == null || manifest.Incoming.Length == 0 || manifest.Old == null || !Enum.IsDefined(manifest.State) ||
                manifest.Incoming.Any(file => !IsJournalFile(directory, file.Final, file.Temporary, "incoming")) ||
                manifest.Old.Any(file => !IsJournalFile(directory, file.Original, file.Backup, "upgrade")))
            {
                throw new IOException("Invalid upgrade journal.");
            }

            return manifest;
        }

        private static bool IsJournalFile(string directory, string original, string staged, string operation)
        {
            var marker = $".chaptarr-{operation}~";
            var name = IOPath.GetFileName(staged);
            var index = name.LastIndexOf(marker, StringComparison.Ordinal);
            return directory.IsParentPath(CanonicalPath(original)) &&
                PathEqualityComparer.Instance.Equals(IOPath.GetDirectoryName(original), IOPath.GetDirectoryName(staged)) &&
                index >= 0 && Guid.TryParseExact(name[(index + marker.Length)..], "N", out _);
        }

    }
}
