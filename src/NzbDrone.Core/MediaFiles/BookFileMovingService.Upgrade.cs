using System.Collections.Generic;
using System.IO;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles
{
    public partial interface IMoveBookFiles
    {
        (string Primary, List<string> Replicas) GetUpgradeDestination(BookFile bookFile, LocalBook localBook) =>
            (GetImportDestinationPath(bookFile, localBook), null);

        void RequireUpgradeReplicaShelf(string destination)
        {
        }

        void PrepareUpgradeFolder(BookFile bookFile, LocalBook localBook)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(bookFile.Path));
        }

        TransferMode StageUpgradeFile(BookFile bookFile, LocalBook localBook, string temporary, bool copyOnly)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(temporary));
            File.Copy(localBook.Path, temporary);
            return TransferMode.Copy;
        }

        void FinishUpgradeFile(BookFile bookFile, LocalBook localBook, TransferMode mode)
        {
        }
    }

    public partial class BookFileMovingService
    {
        public (string Primary, List<string> Replicas) GetUpgradeDestination(BookFile bookFile, LocalBook localBook)
        {
            var path = GetImportDestinationPath(bookFile, localBook, out var replicas, cleanupReplicas: false);
            return (path, replicas);
        }

        public void RequireUpgradeReplicaShelf(string destination)
        {
            RequireImportShelf(destination, null);
        }

        public void PrepareUpgradeFolder(BookFile bookFile, LocalBook localBook)
        {
            EnsureTrackFolder(bookFile, localBook, bookFile.Path);
        }

        public TransferMode StageUpgradeFile(BookFile bookFile, LocalBook localBook, string temporary, bool copyOnly)
        {
            _rootFolderWatchingService.ReportFileSystemChangeBeginning(localBook.Path, bookFile.Path);
            var mode = copyOnly && _configService.CopyUsingHardlinks ? TransferMode.HardLinkOrCopy : TransferMode.Copy;
            return _diskTransferService.TransferFile(localBook.Path, temporary, mode);
        }

        public void FinishUpgradeFile(BookFile bookFile, LocalBook localBook, TransferMode mode)
        {
            // Staging keeps download bytes available for rollback. Any file mutations wait for commit.
            _fileMutationSafetyService.PrepareImportDestination(bookFile, mode);
            _updateBookFileService.ChangeFileDateForFile(bookFile, localBook.Author, localBook.Book);
            _mediaFileAttributeService.SetFilePermissions(bookFile.Path);
        }
    }
}
