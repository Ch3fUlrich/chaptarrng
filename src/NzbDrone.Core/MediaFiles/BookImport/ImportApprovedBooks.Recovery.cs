using System.Collections.Generic;
using System.Linq;
using System.Threading;
using NzbDrone.Core.Download;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        public List<ImportResult> Import(
            List<ImportDecision<LocalBook>> decisions,
            bool replaceExisting,
            DownloadClientItem downloadClientItem = null,
            ImportMode importMode = ImportMode.Auto,
            CancellationToken cancellationToken = default)
        {
            if (_configService?.AllowReplacingAndMovingLibraryFiles != true)
            {
                return ImportUnderRecoveryLease(decisions, replaceExisting, downloadClientItem, importMode, cancellationToken);
            }

            lock (UpgradeJournal.ImportLock)
            {
                return ImportUnderRecoveryLease(decisions, replaceExisting, downloadClientItem, importMode, cancellationToken);
            }
        }

        private void RequireRecoveredUpgradePaths(IEnumerable<string> paths)
        {
            if (_rootFolderService != null)
            {
                UpgradeRecoveryService.RequireRecovered(paths, _rootFolderService, _mediaFileService, _recycleBinProvider, _logger,
                    recover: _configService?.AllowReplacingAndMovingLibraryFiles == true);
            }
        }

        private void RequireRecoveredUpgradePaths(IEnumerable<LocalBook> parts, IEnumerable<BookFile> existingFiles) =>
            RequireRecoveredUpgradePaths(parts.Select(part => part.Path).Concat(existingFiles.SelectMany(file =>
                (file.ReplicaPaths ?? new List<string>()).Prepend(file.Path))));
    }
}
