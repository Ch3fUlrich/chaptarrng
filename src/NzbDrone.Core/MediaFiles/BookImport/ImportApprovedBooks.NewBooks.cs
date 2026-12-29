using System.Collections.Generic;
using System.Linq;
using System.IO;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Books;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private bool IsMissingLibraryFile(BookFile file) =>
            ShelfMountSafety.IsMissingOnAvailableShelf(file, _diskProvider, _rootFolderService);

        private bool RefusesLibraryChanges(LocalBook part, IEnumerable<BookFile> files, bool replaceExisting) =>
            part.IsLibraryConversion ||
            (!part.ExistingFile && (_mediaFileService.GetFileWithPath(part.Path) != null ||
                files.Any(file => (replaceExisting || file.EditionId == part.Edition?.Id) &&
                    (file.Quality == null ? file.MediaType : BookFile.DetermineMediaType(file.Quality)) == BookFile.DetermineMediaType(part.Quality))));

        private bool IsProtectedLibrarySource(string path, Author author)
        {
            if (_configService?.AllowReplacingAndMovingLibraryFiles == true)
            {
                return false;
            }

            var audio = author?.AudiobookRootFolderPath;
            var ebooks = author?.EbookRootFolderPath;
            if (_rootFolderService?.GetBestRootFolder(path) is { } root && root.Path.IsParentPath(path) ||
                audio.IsNotNullOrWhiteSpace() && audio.IsParentPath(path) ||
                ebooks.IsNotNullOrWhiteSpace() && ebooks.IsParentPath(path))
            {
                return true;
            }

            var canonical = UpgradeJournal.CanonicalPath(path);
            return (_rootFolderService?.All()?.Select(folder => folder.Path) ?? Enumerable.Empty<string>())
                .Append(audio).Append(ebooks)
                .Any(rootPath => rootPath.IsNotNullOrWhiteSpace() && UpgradeJournal.CanonicalDirectory(rootPath).IsParentPath(canonical));
        }

        private static bool IsCommittedPart(BookFile file, LocalBook part) =>
            file.EditionId == part.Edition?.Id && file.OriginalFilePath.PathEquals(part.Path) &&
            file.Size == part.Size && file.Modified == part.Modified && File.Exists(file.Path);
    }
}
