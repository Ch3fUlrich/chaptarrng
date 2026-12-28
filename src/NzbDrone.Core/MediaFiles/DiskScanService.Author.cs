using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;

namespace NzbDrone.Core.MediaFiles
{
    public partial class DiskScanService
    {
        // IDiskScanService implementation
        public void Scan(Author author)
        {
            _logger.Debug("[DISK-SCAN] Scanning author: {0}", author.Name);

            var folders = new List<string>();
            if (!string.IsNullOrWhiteSpace(author.Path))
            {
                folders.Add(author.Path);
            }
            if (!string.IsNullOrWhiteSpace(author.AudiobookRootFolderPath))
            {
                folders.Add(author.AudiobookRootFolderPath);
            }
            if (!string.IsNullOrWhiteSpace(author.EbookRootFolderPath))
            {
                folders.Add(author.EbookRootFolderPath);
            }

            if (_configService?.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Enforce)
            {
                // Stored file paths are evidence of this author's actual scan scope, even when
                // the naming configuration or shelf assignments have changed since import.
                var directories = _mediaFileService.GetMappedFilePathEvidenceByAuthor(author.Id, "audiobook")
                    .Select(file => Path.GetDirectoryName(file.Path))
                    .Where(path => path.IsNotNullOrWhiteSpace())
                    .Distinct(PathEqualityComparer.Instance)
                    .OrderBy(path => path.Length);
                foreach (var directory in directories)
                {
                    if (folders.Any(path => path.PathEquals(directory) || path.IsParentPath(directory)))
                    {
                        continue;
                    }

                    var root = _rootFolderService.GetBestRootFolder(directory);
                    if (root != null && root.Path.IsParentPath(directory) &&
                        !ExcludedSubFoldersRegex.IsMatch(root.Path.GetRelativePath(directory) + Path.DirectorySeparatorChar))
                    {
                        folders.Add(directory);
                    }
                }
            }

            if (folders.Any())
            {
                ProcessFolders(folders.Distinct().ToList(), CancellationToken.None);
            }
        }

    }
}
