using System.Linq;
using NzbDrone.Common.Disk;
using NzbDrone.Core.MediaFiles.BookImport;

namespace NzbDrone.Core.MediaFiles
{
    internal static class ShelfMountSafety
    {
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
