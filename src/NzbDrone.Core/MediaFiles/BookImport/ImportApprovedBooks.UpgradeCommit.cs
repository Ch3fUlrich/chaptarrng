using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.MediaFiles.Events;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private void EnsureImportedEditionMonitored(Edition edition, LocalBook localBook, Book book)
        {
            if (edition == null)
            {
                return;
            }

            try
            {
                if (localBook.DisableReleaseSwitching && book.AnyEditionOk)
                {
                    book.AnyEditionOk = false;
                    _bookService.UpdateBook(book);
                }

                if (!edition.Monitored || edition.Id != localBook.Edition.Id)
                {
                    _editionService.SetMonitored(edition, false);
                }
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "[EDITION-IMPORT] Failed to update monitored edition for book {0}", book.Id);
            }
        }

        private void WriteTagsForCommittedFiles(IEnumerable<PendingFileCommit> pendingFileCommits)
        {
            foreach (var commit in (pendingFileCommits ?? Enumerable.Empty<PendingFileCommit>()).Where(commit => !commit.DatabaseCommitted))
            {
                if (commit.PlannedUpgrade)
                {
                    try
                    {
                        _bookFileMover.FinishUpgradeFile(commit.BookFile, commit.LocalBook, commit.UpgradeTransferMode);
                    }
                    catch (Exception ex)
                    {
                        _logger.Warn(ex, "Could not set attributes for committed upgrade file '{0}'.", commit.DestinationPath);
                    }
                }

                EnsureImportedEditionMonitored(commit.ImportedEdition, commit.LocalBook, commit.LocalBook.Book);
                if (commit.Relocation)
                {
                    _eventAggregator.PublishEvent(new BookFileRenamedEvent(commit.Author, commit.BookFile, commit.SourcePath));
                }

                TryWriteTags(commit.BookFile, !commit.InPlace && !commit.Relocation, commit.InPlace ? "SCAN" : "TRANSFER");
                if (!commit.InPlace)
                {
                    ImportCommittedExtras(commit.LocalBook, commit.BookFile, commit.CopyOnly);
                }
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
            if (pendingFileCommit == null || pendingFileCommit.DatabaseCommitted || pendingFileCommit.PlannedUpgrade)
            {
                return;
            }

            var destinationCleared = RollbackTransferredFile(pendingFileCommit);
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

    }
}
