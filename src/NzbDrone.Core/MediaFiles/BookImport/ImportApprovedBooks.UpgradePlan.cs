using System;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.IO;
using System.Linq;
using System.Runtime.ExceptionServices;
using System.Threading;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.RootFolders;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private static readonly ConcurrentDictionary<int, byte> UpgradingBooks = new();
        private static readonly IDisposable NoUpgradeLease = new UpgradeBookLease(null);

        private static IDisposable AcquireUpgradeBook(int bookId, bool needed) =>
            !needed ? NoUpgradeLease : UpgradingBooks.TryAdd(bookId, 0) ? new UpgradeBookLease(bookId) : null;

        private sealed class UpgradeBookLease(int? bookId) : IDisposable
        {
            public void Dispose()
            {
                if (bookId.HasValue)
                {
                    UpgradingBooks.TryRemove(bookId.Value, out _);
                }
            }
        }

        private static bool IsUnmatchedAudioPart(LocalBook part) =>
            part?.Book?.Id is not > 0 && part?.Path is { } path &&
            MediaFileExtensions.AudioExtensions.Contains(Path.GetExtension(path)) &&
            !string.Equals(Path.GetFileNameWithoutExtension(path), "sample", StringComparison.OrdinalIgnoreCase);

        private static PendingFileCommit PlanInPlaceUpgradeFile(BookFile bookFile, LocalBook localBook, Edition edition, Author author) =>
            new()
            {
                BookFile = bookFile,
                ImportedEdition = edition,
                LocalBook = localBook,
                Author = author,
                SourcePath = localBook.Path,
                DestinationPath = bookFile.Path,
                InPlace = true
            };

        private RootFolder GetCalibreDestination(LocalBook localBook, string source)
        {
            if (_rootFolderService == null || _calibre == null ||
                !MediaFileExtensions.TextExtensions.Contains(Path.GetExtension(source) ?? string.Empty))
            {
                return null;
            }

            var path = localBook.Author?.EbookPath;
            path = path.IsNotNullOrWhiteSpace() ? path : localBook.Author?.Path;
            var root = path.IsNotNullOrWhiteSpace() ? _rootFolderService.GetBestRootFolder(path) : null;
            return root?.IsCalibreLibrary == true && root.CalibreSettings != null ? root : null;
        }

        private PendingFileCommit PlanUpgradeFile(BookFile bookFile, LocalBook localBook, Edition edition, Author author,
            List<BookFile> filesToReplace, bool copyOnly, BookImportBatchState batch, bool relocation)
        {
            var (destination, replicas) = _bookFileMover.GetUpgradeDestination(bookFile, localBook);
            if (relocation)
            {
                RequireFreeRelocationDestination(bookFile, destination);
                if (bookFile.ReplicaPaths?.Count > 0 || replicas?.Count > 0)
                {
                    throw new IOException("Relocation with managed replicas must be done through Organize.");
                }
            }

            bookFile.Path = destination;
            bookFile.CalibreId = bookFile.CalibreId == 0
                ? filesToReplace.FirstOrDefault(file => file.CalibreId != 0)?.CalibreId ?? 0
                : bookFile.CalibreId;
            var commit = new PendingFileCommit
            {
                BookFile = bookFile,
                ImportedEdition = edition,
                LocalBook = localBook,
                Author = author,
                SourcePath = localBook.Path,
                DestinationPath = destination,
                CopyOnly = copyOnly,
                PlannedUpgrade = true,
                ProposedReplicas = replicas,
                Relocation = relocation
            };

            commit.DatabaseRowsToReplace.AddRange(filesToReplace);
            if (!relocation)
            {
                ResolveBookFilePathConflict(bookFile, localBook, commit, batch);
            }

            return commit;
        }

        private void RequireFreeRelocationDestination(BookFile file, string destination)
        {
            if (!file.Path.PathEquals(destination) &&
                (File.Exists(destination) || Directory.Exists(destination) || new FileInfo(destination).LinkTarget != null ||
                 _mediaFileService.GetFileWithPath(destination) != null))
            {
                throw new IOException($"Relocation destination '{destination}' is occupied or tracked. Choose a free destination.");
            }
        }

        private bool CommitBookUpgrade(List<BookFile> filesToAdd, List<PendingFileCommit> commits,
            BookImportBatchState batch, CancellationToken cancellationToken, Action<bool> cleanupFailedCommit)
        {
            var rollbackComplete = true;
            var committed = false;
            var persisting = false;
            Exception persistenceError = null;
            UpgradeJournal journal = null;
            var media = _mediaFileService as MediaFileService;
            try
            {
                var planned = commits.Where(commit => commit.PlannedUpgrade).ToArray();
                var kept = commits.Where(commit => commit.InPlace).Select(commit => commit.BookFile).ToArray();
                var keptPaths = kept.SelectMany(file => (file.ReplicaPaths ?? new List<string>()).Prepend(file.Path))
                    .Where(path => path.IsNotNullOrWhiteSpace()).Select(UpgradeJournal.CanonicalPath)
                    .ToHashSet(PathEqualityComparer.Instance);
                var keptIds = kept.Select(file => file.Id).Where(id => id > 0).ToHashSet();
                foreach (var commit in planned)
                {
                    commit.DatabaseRowsToReplace.RemoveAll(file => keptIds.Contains(file.Id) ||
                        keptPaths.Contains(UpgradeJournal.CanonicalPath(file.Path)));
                }

                var old = PlanOldUpgradeFiles(planned, keptPaths);
                var transfers = PlanUpgradeTransfers(planned, old);
                RequireRecoveredUpgradePaths(transfers.Select(transfer => transfer.Incoming.Final));
                var stagedFiles = transfers.Select(transfer => transfer.Incoming).ToArray();
                RequireUpgradeFreeSpace(stagedFiles);
                if (_rootFolderService != null)
                {
                    journal = PrepareLibraryUpgrade(planned, stagedFiles, old);
                }

                foreach (var commit in planned)
                {
                    _bookFileMover.PrepareUpgradeFolder(commit.BookFile, commit.LocalBook);
                }

                journal ??= UpgradeJournal.Prepare(stagedFiles, old);
                foreach (var (commit, incoming, primary) in transfers)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    var mode = _bookFileMover.StageUpgradeFile(commit.BookFile, commit.LocalBook, incoming.Temporary, !primary || commit.CopyOnly, incoming.Final);
                    journal.RecordStaged(incoming);
                    if (primary)
                    {
                        commit.UpgradeTransferMode = mode;
                    }
                }

                cancellationToken.ThrowIfCancellationRequested();
                journal.Seal();
                journal.Swap();
                persisting = true;
                var replaced = GetDatabaseRowsToReplace(commits, batch);
                if (media != null)
                {
                    media.ReplaceMany(filesToAdd, replaced, DeleteMediaFileReason.Upgrade, journal.Id);
                }
                else
                {
                    _mediaFileService.ReplaceMany(filesToAdd, replaced, DeleteMediaFileReason.Upgrade);
                }

                committed = true;
            }
            catch (Exception ex)
            {
                if (persisting)
                {
                    persistenceError = ex;
                }

                batch.UpgradeFailureReason = ex.Message;
                _logger.Error(ex, "Book upgrade failed. Originals and download files are retained for recovery.");
            }
            finally
            {
                if (journal != null)
                {
                    using (journal)
                    {
                        // Read the transaction receipt even on failure: a lost database connection
                        // can report an error after the server has durably committed.
                        rollbackComplete = journal.Finish(id => committed = committed || media?.HasUpgradeCommit(id) == true,
                            id => media?.ClearUpgradeCommit(id), _recycleBinProvider, _logger, path => UpgradeRecoveryService.GetTrackedFile(_mediaFileService, path));
                    }
                }
            }

            if (!committed)
            {
                cleanupFailedCommit(rollbackComplete);
                if (persistenceError != null)
                {
                    ExceptionDispatchInfo.Capture(persistenceError).Throw();
                }
            }

            return committed;
        }

        private UpgradeJournal PrepareLibraryUpgrade(IEnumerable<PendingFileCommit> planned,
            UpgradeJournal.IncomingFile[] incoming, UpgradeJournal.OldFile[] old)
        {
            var paths = planned.SelectMany(commit => commit.DatabaseRowsToReplace.SelectMany(file =>
                (file.ReplicaPaths ?? new List<string>()).Prepend(file.Path)).Append(commit.DestinationPath))
                .Concat(planned.Where(commit => commit.Relocation).Select(commit => commit.SourcePath))
                .Concat(incoming.Select(file => file.Final)).Distinct(PathEqualityComparer.Instance).ToArray();
            var roots = _rootFolderService.All() ?? new List<RootFolder>();
            var usedRoots = new HashSet<string>(PathEqualityComparer.Instance);
            foreach (var path in paths)
            {
                var root = roots.Where(root => root.Path.IsParentPath(path)).OrderByDescending(root => root.Path.Length).FirstOrDefault();
                if (root == null || !path.PathEquals(UpgradeJournal.CanonicalPath(path)))
                {
                    throw new IOException($"Cannot journal upgrade for '{path}'. It must be inside a registered library root without a redirected path.");
                }

                if (usedRoots.Add(root.Path))
                {
                    ShelfMountSafety.RequireAvailable(root.Path, _diskProvider, _mediaFileService);
                }
            }

            var receiving = usedRoots.Where(root => root.IsParentPath(incoming[0].Final)).OrderByDescending(root => root.Length).First();
            return UpgradeJournal.PrepareAtRoot(incoming, old, receiving, usedRoots);
        }

        private static UpgradeJournal.OldFile[] PlanOldUpgradeFiles(IEnumerable<PendingFileCommit> commits, ISet<string> keptPaths) =>
            commits.SelectMany(commit => commit.DatabaseRowsToReplace.SelectMany(file =>
                    (file.ReplicaPaths ?? new List<string>()).Prepend(file.Path).Select(path => (Commit: commit, Path: path, File: file))))
                .Where(item => item.Path.IsNotNullOrWhiteSpace() && File.Exists(item.Path) &&
                    !keptPaths.Contains(UpgradeJournal.CanonicalPath(item.Path)))
                .DistinctBy(item => UpgradeJournal.CanonicalPath(item.Path), PathEqualityComparer.Instance)
                .Select(item => UpgradeJournal.OldFile.Create(item.Path, RecycleSubfolder(item.Commit, item.Path)) with
                {
                    Tracked = UpgradeJournal.TrackedFile.From(item.File)
                })
                .ToArray();

        private List<(PendingFileCommit Commit, UpgradeJournal.IncomingFile Incoming, bool Primary)> PlanUpgradeTransfers(
            IEnumerable<PendingFileCommit> commits, UpgradeJournal.OldFile[] old)
        {
            var oldPaths = old.Select(file => file.Original).ToHashSet(PathEqualityComparer.Instance);
            var transfers = new List<(PendingFileCommit, UpgradeJournal.IncomingFile, bool)>();
            foreach (var commit in commits)
            {
                var primary = UpgradeJournal.IncomingFile.Create(commit.SourcePath, commit.DestinationPath, !commit.CopyOnly);
                transfers.Add((commit, primary, true));
                var replicas = new List<string>();
                foreach (var path in (commit.ProposedReplicas ?? new List<string>()).Distinct(PathEqualityComparer.Instance))
                {
                    var final = UpgradeJournal.CanonicalPath(path);
                    if (final.PathEquals(primary.Final))
                    {
                        continue;
                    }

                    if (!oldPaths.Contains(final) && (File.Exists(final) || Directory.Exists(final)))
                    {
                        _logger.Warn("Ebook replica destination already exists, leaving it unmanaged: {0}", final);
                        continue;
                    }

                    _bookFileMover.RequireUpgradeReplicaShelf(final);
                    transfers.Add((commit, UpgradeJournal.IncomingFile.Create(commit.SourcePath, final, removeSource: false), false));
                    replicas.Add(path);
                }

                commit.BookFile.ReplicaPaths = replicas;
            }

            return transfers;
        }

        private static string RecycleSubfolder(PendingFileCommit commit, string oldPath)
        {
            var root = commit.LocalBook.AudiobookShelfRoot ?? commit.Author?.GetRootFolderForQuality(commit.LocalBook.Quality.Quality);
            var directory = Path.GetDirectoryName(oldPath);
            return root.IsNotNullOrWhiteSpace() && root.IsParentPath(directory) ? root.GetRelativePath(directory) : string.Empty;
        }

        private static void RejectPreparedUpgrade(List<ImportResult> groupResults, List<ImportResult> allResults, string reason)
        {
            var offset = allResults.Count - groupResults.Count;
            for (var i = 0; i < groupResults.Count; i++)
            {
                if (groupResults[i].Result == ImportResultType.Imported)
                {
                    allResults[offset + i] = new ImportResult(groupResults[i].ImportDecision,
                        reason ?? "Upgrade deferred because the complete replacement could not be committed.");
                }
            }
        }
    }
}
