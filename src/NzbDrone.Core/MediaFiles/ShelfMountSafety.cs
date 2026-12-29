using System;
using System.IO;
using System.Linq;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.MediaFiles.BookImport;

namespace NzbDrone.Core.MediaFiles
{
    internal static class ShelfMountSafety
    {
        internal static bool IsMissingOnAvailableShelf(BookFile file, IDiskProvider disk, IRootFolderService roots)
        {
            if (disk == null || roots == null || file.Path.IsNullOrWhiteSpace() || file.CalibreId > 0)
            {
                return false;
            }

            try
            {
                return Missing(file.Path) && (file.ReplicaPaths?.All(Missing) ?? true);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                return false;
            }

            bool Missing(string path) => path.IsNotNullOrWhiteSpace() && !disk.FileExists(path) &&
                roots.GetBestRootFolder(path) is { } root && root.Path.IsParentPath(path) &&
                disk.FolderExists(root.Path) && !disk.FolderEmpty(root.Path);
        }

        public static void RequireAvailable(string root, IDiskProvider disk, IMediaFileService media, bool allowMissing = false)
        {
            if (!disk.FolderExists(root))
            {
                if (allowMissing)
                {
                    return;
                }

                throw new RootFolderNotFoundException($"Root folder '{root}' was not found.");
            }

            if (IsEmptyWithTrackedFiles(root, disk, media))
            {
                throw new RootFolderNotFoundException($"Root folder '{root}' is empty but has tracked files. Check that the shelf is mounted.");
            }
        }

        public static bool IsEmptyWithTrackedFiles(string root, IDiskProvider disk, IMediaFileService media)
        {
            if (media == null || !disk.FolderEmpty(root))
            {
                return false;
            }

            return media is MediaFileService concrete
                ? concrete.HasTrackedFiles(root)
                : media.GetFilesWithBasePath(root, null)?.Any() == true;
        }
    }
}
