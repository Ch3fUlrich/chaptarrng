using NzbDrone.Common.Extensions;

namespace NzbDrone.Core.MediaFiles
{
    public partial class BookFileMovingService
    {
        private string RequireImportShelf(string path, string assignedRoot, bool allowMissing = false)
        {
            var root = assignedRoot.IsNotNullOrWhiteSpace() && assignedRoot.IsParentPath(path)
                ? assignedRoot
                : _rootFolders?.GetBestRootFolder(path)?.Path ?? assignedRoot;
            if (root.IsNotNullOrWhiteSpace())
            {
                ShelfMountSafety.RequireAvailable(root, _diskProvider, _mediaFileService, allowMissing);
            }

            return path;
        }
    }
}
