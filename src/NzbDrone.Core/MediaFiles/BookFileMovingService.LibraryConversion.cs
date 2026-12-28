using System.Collections.Generic;
using NzbDrone.Common;
using System.IO;
using System.Linq;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles
{
    public partial class BookFileMovingService
    {
        private static string GetLibraryConversionFolder(LocalBook localBook, BookFile bookFile)
        {
            if (localBook?.IsLibraryConversion != true)
            {
                return null;
            }

            var sourceFolders = (localBook.GeneratedConversionSourcePaths ?? new List<string>())
                .Where(path => path.IsNotNullOrWhiteSpace())
                .Select(Path.GetDirectoryName)
                .Where(folder => folder.IsNotNullOrWhiteSpace())
                .Distinct(PathEqualityComparer.Instance)
                .ToList();

            if (sourceFolders.Count == 0)
            {
                return null;
            }

            string bookFolder;

            if (sourceFolders.Count == 1)
            {
                bookFolder = sourceFolders[0];
            }
            else
            {
                // Disc subfolders only: every source folder must be a disc-named direct child of
                // one parent, which is how Audiobookshelf and most players read a single book laid
                // out as CD1/CD2. Anything else, such as files spread across sibling book folders,
                // falls back to naming rather than climbing to the author folder.
                if (!sourceFolders.All(folder => DiscFolderRegex.IsMatch(Path.GetFileName(folder) ?? string.Empty)))
                {
                    return null;
                }

                var parents = sourceFolders
                    .Select(Path.GetDirectoryName)
                    .Distinct(PathEqualityComparer.Instance)
                    .ToList();

                if (parents.Count != 1 || parents[0].IsNullOrWhiteSpace())
                {
                    return null;
                }

                bookFolder = parents[0];
            }

            var rootFolder = localBook.AudiobookShelfRoot ?? localBook.Author?.GetRootFolderForQuality(bookFile?.Quality?.Quality);

            // Never write outside the library, and never loose into the root folder itself.
            if (rootFolder.IsNullOrWhiteSpace() || !rootFolder.IsParentPath(bookFolder))
            {
                return null;
            }

            return bookFolder;
        }

    }
}
