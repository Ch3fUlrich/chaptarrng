using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private bool RollbackFailedBookUpgrade(BookImportBatchState batch, List<PendingFileCommit> commits,
            List<ImportResult> groupResults, List<ImportResult> allResults, bool previouslyRejectedPart)
        {
            if (!batch.RequireCompleteUpgrade || !commits.Any(commit => commit.DatabaseRowsToReplace.Count > 0 || commit.StagedReplacements.Count > 0) ||
                (!previouslyRejectedPart && groupResults.All(result => result.Result == ImportResultType.Imported)))
            {
                return false;
            }

            RollbackPendingFileCommits(commits);
            var offset = allResults.Count - groupResults.Count;
            for (var index = 0; index < groupResults.Count; index++)
            {
                if (groupResults[index].Result == ImportResultType.Imported)
                {
                    allResults[offset + index] = new ImportResult(groupResults[index].ImportDecision,
                        "Upgrade rolled back because another file for this book failed to import.");
                }
            }

            return true;
        }

        private void EnsureImportedEditionMonitored(Edition edition, LocalBook localBook, Book book)
        {
            if (edition == null || (edition.Monitored && edition.Id == localBook.Edition.Id))
            {
                return;
            }

            try
            {
                _editionService.SetMonitored(edition, false);
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "[EDITION-IMPORT] Failed to update monitored edition for book {0}", book.Id);
            }
        }

        private void FinalizePendingFileCommits(IEnumerable<PendingFileCommit> pendingFileCommits)
        {
            var stopwatch = Stopwatch.StartNew();
            var finalized = 0;

            foreach (var commit in pendingFileCommits ?? Enumerable.Empty<PendingFileCommit>())
            {
                foreach (var (oldFile, backupPath) in commit.StagedReplacements)
                {
                    try
                    {
                        if (!File.Exists(backupPath))
                        {
                            continue;
                        }

                        var subfolder = string.Empty;
                        try
                        {
                            var rootFolderPath = commit.LocalBook.AudiobookShelfRoot ??
                                commit.Author?.GetRootFolderForQuality(commit.LocalBook.Quality.Quality);
                            var oldFileDirectory = Path.GetDirectoryName(backupPath);

                            if (!string.IsNullOrWhiteSpace(rootFolderPath) && !string.IsNullOrWhiteSpace(oldFileDirectory))
                            {
                                subfolder = rootFolderPath.GetRelativePath(oldFileDirectory);
                            }
                        }
                        catch
                        {
                            subfolder = string.Empty;
                        }

                        _recycleBinProvider.DeleteFile(backupPath, subfolder);
                        finalized++;
                    }
                    catch (Exception ex)
                    {
                        // The database now points at the new file. Retaining a clearly-named
                        // backup is safer than turning cleanup trouble into a false import failure.
                        _logger.Error(ex, "[CLEAN-IMPORT] New BookFile committed, but old backup could not be recycled and was retained: {0}", backupPath);
                    }
                    finally
                    {
                        UpgradeBackupRecovery.Finish(oldFile.Path, backupPath);
                    }
                }
            }

            stopwatch.Stop();
            if (finalized > 0)
            {
                _logger.Debug("[PERFORMANCE] Finalized {0} committed upgrade backups in {1}ms", finalized, stopwatch.ElapsedMilliseconds);
            }
        }

        private void WriteTagsForCommittedFiles(IEnumerable<PendingFileCommit> pendingFileCommits)
        {
            foreach (var commit in (pendingFileCommits ?? Enumerable.Empty<PendingFileCommit>()).Where(commit => !commit.DatabaseCommitted))
            {
                EnsureImportedEditionMonitored(commit.ImportedEdition, commit.LocalBook, commit.LocalBook.Book);
                TryWriteTags(commit.BookFile, true, "TRANSFER");
                ImportCommittedExtras(commit.LocalBook, commit.BookFile, commit.CopyOnly);
            }
        }

        private void ImportCommittedExtras(LocalBook localBook, BookFile bookFile, bool copyOnly)
        {
            try
            {
                _extraService.ImportTrack(localBook, bookFile, copyOnly);
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "[CLEAN-IMPORT] Failed to import extras for: {0}", localBook.Path);
            }
        }

        private void RollbackPendingFileCommits(IEnumerable<PendingFileCommit> pendingFileCommits)
        {
            foreach (var commit in (pendingFileCommits ?? Enumerable.Empty<PendingFileCommit>()).Reverse())
            {
                RollbackPendingFileCommit(commit);
            }
        }

        private void RollbackPendingFileCommit(PendingFileCommit pendingFileCommit)
        {
            if (pendingFileCommit == null || pendingFileCommit.DatabaseCommitted)
            {
                return;
            }

            var destinationCleared = RollbackTransferredFile(pendingFileCommit);
            RollbackStagedReplacements(
                pendingFileCommit.StagedReplacements,
                destinationCleared ? null : pendingFileCommit.DestinationPath);

            if (!destinationCleared && _diskProvider != null)
            {
                // The failed transfer still exists at its destination and could not be
                // returned without overwriting a newly occupied source path. Keep that
                // real file visible to the user instead of leaving it row-less.
                BookImportUnmappedFileHelper.TryEnsureUnmapped(
                    _mediaFileService,
                    _diskProvider,
                    pendingFileCommit.DestinationPath,
                    _logger,
                    "[CLEAN-IMPORT-ROLLBACK]",
                    pendingFileCommit.BookFile?.AllTags,
                    pendingFileCommit.BookFile?.DurationSeconds);
            }
        }

        private bool RollbackTransferredFile(PendingFileCommit pendingFileCommit)
        {
            var sourcePath = pendingFileCommit.SourcePath;
            var destinationPath = pendingFileCommit.DestinationPath;
            if (sourcePath.IsNullOrWhiteSpace() ||
                destinationPath.IsNullOrWhiteSpace() ||
                sourcePath.PathEquals(destinationPath) ||
                !File.Exists(destinationPath))
            {
                return true;
            }

            try
            {
                if (pendingFileCommit.CopyOnly)
                {
                    File.Delete(destinationPath);
                }
                else
                {
                    var sourceDirectory = Path.GetDirectoryName(sourcePath);
                    if (sourceDirectory.IsNotNullOrWhiteSpace())
                    {
                        Directory.CreateDirectory(sourceDirectory);
                    }

                    if (File.Exists(sourcePath))
                    {
                        _logger.Error("[CLEAN-IMPORT] Cannot move failed import back because the original source path is occupied. Retaining destination for recovery: {0}", destinationPath);
                        return false;
                    }

                    File.Move(destinationPath, sourcePath);
                }

                return !File.Exists(destinationPath);
            }
            catch (Exception ex)
            {
                _logger.Error(ex, "[CLEAN-IMPORT] Failed to reverse transferred file after database failure: {0} -> {1}", destinationPath, sourcePath);
                return false;
            }
        }

        private void RollbackStagedReplacements(
            List<(BookFile OldFile, string BackupPath)> stagedReplacements,
            string blockedDestinationPath = null)
        {
            if (stagedReplacements == null || stagedReplacements.Count == 0)
            {
                return;
            }

            for (var i = stagedReplacements.Count - 1; i >= 0; i--)
            {
                var (oldFile, backupPath) = stagedReplacements[i];
                try
                {
                    if (oldFile == null || string.IsNullOrWhiteSpace(oldFile.Path) || string.IsNullOrWhiteSpace(backupPath))
                    {
                        continue;
                    }

                    if (!File.Exists(backupPath))
                    {
                        continue;
                    }

                    if (blockedDestinationPath.IsNotNullOrWhiteSpace() && oldFile.Path.PathEquals(blockedDestinationPath))
                    {
                        _logger.Error("[CLEAN-IMPORT] Retaining staged backup because the failed destination could not be cleared: {0}", backupPath);
                        continue;
                    }

                    // Overwrite any partially transferred file at the original path.
                    File.Move(backupPath, oldFile.Path, true);
                }
                catch (Exception ex)
                {
                    _logger.Warn(ex, "[CLEAN-IMPORT] Failed to rollback staged replacement: {0} -> {1}", backupPath, oldFile?.Path);
                }
                finally
                {
                    if (oldFile?.Path != null && backupPath != null)
                    {
                        UpgradeBackupRecovery.Finish(oldFile.Path, backupPath);
                    }
                }
            }
        }

    }
}
