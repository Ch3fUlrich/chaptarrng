using System;
using System.Collections.Generic;
using System.Linq;
using NzbDrone.Core.MediaFiles.Events;

namespace NzbDrone.Core.MediaFiles
{
    public partial class MediaFileService
    {
        public void ReplaceMany(List<BookFile> bookFiles, List<BookFile> replacedFiles, DeleteMediaFileReason reason)
            => ReplaceMany(bookFiles, replacedFiles, reason, null);

        internal void ReplaceMany(List<BookFile> bookFiles, List<BookFile> replacedFiles, DeleteMediaFileReason reason, Guid? upgradeId)
        {
            bookFiles ??= new List<BookFile>();
            replacedFiles ??= new List<BookFile>();

            var insertedFiles = bookFiles.Where(file => file.Id == 0).ToList();
            var updatedIds = bookFiles.Where(file => file.Id > 0).Select(file => file.Id).ToHashSet();
            replacedFiles = replacedFiles.Where(file => file != null && !updatedIds.Contains(file.Id)).ToList();
            var eventBookFiles = HydrateForDeleteEvents(replacedFiles);

            if (upgradeId is { } id && _mediaFileRepository is MediaFileRepository repository)
            {
                repository.ReplaceMany(bookFiles, replacedFiles, id);
            }
            else
            {
                _mediaFileRepository.ReplaceMany(bookFiles, replacedFiles);
            }

            PurgeIngestQueueEntries(replacedFiles);

            foreach (var replacedFile in eventBookFiles)
            {
                try
                {
                    _eventAggregator.PublishEvent(new BookFileDeletedEvent(replacedFile, reason) { ReplicasManagedByUpgrade = upgradeId.HasValue });
                }
                catch (Exception ex)
                {
                    // Persistence has committed. Never report an atomic replacement as failed
                    // (and trigger disk rollback) because a downstream observer failed.
                    _logger.Error(ex, "Failed publishing BookFileDeletedEvent after committed replacement for {0}", replacedFile.Path);
                }
            }

            if (insertedFiles.Count > 0)
            {
                try
                {
                    _eventAggregator.PublishEvent(new BookFilesAddedEvent(insertedFiles));
                }
                catch (Exception ex)
                {
                    _logger.Error(ex, "Failed publishing BookFilesAddedEvent after committed replacement of {0} files", insertedFiles.Count);
                }
            }
        }

        internal bool HasUpgradeCommit(Guid id) =>
            _mediaFileRepository is MediaFileRepository repository && repository.HasUpgradeCommit(id);

        internal void ClearUpgradeCommit(Guid id)
        {
            if (_mediaFileRepository is MediaFileRepository repository)
            {
                repository.ClearUpgradeCommit(id);
            }
        }
    }
}
