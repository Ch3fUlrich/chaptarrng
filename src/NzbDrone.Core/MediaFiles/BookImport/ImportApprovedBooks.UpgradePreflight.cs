using System;
using System.IO;
using System.Linq;
using NzbDrone.Common;
using NzbDrone.Core.Books;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private void RequireUpgradeFreeSpace(UpgradeJournal.IncomingFile[] incoming)
        {
            if (_diskProvider == null || _configService == null || _configService.SkipFreeSpaceCheckWhenImporting)
            {
                return;
            }

            var folders = incoming.GroupBy(file => Path.GetDirectoryName(file.Final), PathEqualityComparer.Instance)
                .Select(group => (Folder: group.Key, Size: group.Sum(file => file.Size),
                    Mount: _diskProvider.GetMount(group.Key)?.RootDirectory)).ToArray();
            var total = folders.Sum(folder => folder.Size);
            var reserve = Math.Max(0, _configService.MinimumFreeSpaceWhenImporting) * 1024L * 1024L;
            var unknownMount = folders.Any(folder => string.IsNullOrWhiteSpace(folder.Mount));
            foreach (var volume in folders.GroupBy(folder => folder.Mount, PathEqualityComparer.Instance))
            {
                var required = checked((unknownMount ? total : volume.Sum(folder => folder.Size)) + reserve);
                foreach (var folder in volume)
                {
                    var available = _diskProvider.GetAvailableSpace(folder.Folder);
                    if (!available.HasValue || available.Value < required)
                    {
                        throw new IOException($"The complete upgrade needs {required} bytes at '{folder.Folder}'. Available space: {available?.ToString() ?? "unknown"}.");
                    }
                }
            }
        }

        private void CleanupFailedBookCommit(bool createdCopy, Book book, Edition edition,
            string conversionDownloadId, string workFolder, bool rollbackComplete)
        {
            CleanupNewBookInstanceIfEmpty(createdCopy, book, edition, null);
            try
            {
                if (!string.IsNullOrWhiteSpace(conversionDownloadId))
                {
                    const string error = "Converted M4B could not be committed.";
                    _conversionTrackingService?.Fail(conversionDownloadId, error);
                    _conversionJobService?.Fail(conversionDownloadId, error);
                }
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "Could not record the failed conversion import for '{0}'.", conversionDownloadId);
            }

            if (rollbackComplete)
            {
                CleanupConversionWorkFolder(workFolder);
            }
        }
    }
}
