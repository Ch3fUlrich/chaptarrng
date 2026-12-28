using System.IO;

namespace NzbDrone.Common.Disk
{
    public partial interface IDiskTransferService
    {
        TransferMode MoveFolderToNewPath(string sourcePath, string targetPath);
    }

    public partial class DiskTransferService
    {
        public TransferMode TransferFolder(string sourcePath, string targetPath, TransferMode mode)
        {
            return TransferFolder(sourcePath, targetPath, mode, overwrite: true);
        }

        public TransferMode MoveFolderToNewPath(string sourcePath, string targetPath)
        {
            return TransferFolder(sourcePath, targetPath, TransferMode.Move, overwrite: false);
        }

        private void RequireNewFolderDestination(string targetPath)
        {
            if (_diskProvider.FolderExists(targetPath) || _diskProvider.FileExists(targetPath))
            {
                throw new IOException($"Destination '{targetPath}' already exists. Choose a new author folder.");
            }
        }

        private TransferMode MoveAuthorFile(string sourcePath, string targetPath)
        {
            // Avoid the overwrite and partial-move cleanup paths, which can remove a
            // destination created by another writer during a cross-volume move.
            _diskProvider.MoveFile(sourcePath, targetPath);
            return TransferMode.Move;
        }

        private static string DescribeMountRoot(IMount mount)
        {
            return mount != null && !string.IsNullOrWhiteSpace(mount.RootDirectory) ? mount.RootDirectory : "unknown";
        }

        private static string DescribeDriveFormat(string driveFormat)
        {
            return !string.IsNullOrWhiteSpace(driveFormat) ? driveFormat : "unknown";
        }

    }
}
