using System;
using System.IO;
using NzbDrone.Common.Disk;

namespace NzbDrone.Core.MediaFiles
{
    public partial class DiskScanService
    {
        private bool CanScanShelf(string root, string folder)
        {
            try
            {
                if (_diskProvider.FolderExists(root) && ShelfMountSafety.IsEmptyWithTrackedFiles(root, _diskProvider, _mediaFileService))
                {
                    _logger.Warn("Skipping scan of {0}: root folder {1} is empty but has tracked files. Check that the shelf is mounted.", folder, root);
                    return false;
                }

                return true;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _logger.Warn(ex, "Skipping unreadable shelf '{0}'. Its tracked files were retained.", root);
                return false;
            }
        }

        private bool CanCleanMissingFolder(string folder)
        {
            if (_diskProvider is not DiskProviderBase)
            {
                return true;
            }

            try
            {
                // Unlike Directory.Exists, this distinguishes denied traversal from a missing folder.
                File.GetAttributes(folder);
                return false;
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                return true;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _logger.Warn(ex, "Skipping unreadable scan folder '{0}'. Its tracked files were retained.", folder);
                return false;
            }
        }
    }
}
