using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Download;
using NzbDrone.Core.History;
using NzbDrone.Core.Parser.Model;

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

        private bool IsCommittedPart(BookFile file, LocalBook part)
        {
            if (file.EditionId != part.Edition?.Id || !file.OriginalFilePath.PathEquals(part.Path))
            {
                return false;
            }

            var libraryFile = new FileInfo(file.Path);
            if (!libraryFile.Exists || libraryFile.Length != file.Size)
            {
                return false;
            }

            if (file.MatchProvenance?.ImportSourceSize is { } sourceSize)
            {
                return sourceSize == part.Size &&
                    (file.MatchProvenance.ImportSourceModified == part.Modified || UpgradeFileIdentity.IsSameFile(part.Path, file.Path));
            }

            return (file.Size == part.Size && file.Modified == part.Modified) ||
                _historyService?.GetByBook(part.Book.Id, EntityHistoryEventType.BookFileImported)?.Any(entry =>
                    entry.Date >= part.Modified && entry.EditionId == file.EditionId &&
                    entry.Data.GetValueOrDefault("FileId") == file.Id.ToString() &&
                    entry.Data.GetValueOrDefault("DroppedPath").PathEquals(part.Path) &&
                    entry.Data.GetValueOrDefault("ImportedPath").PathEquals(file.Path) &&
                    long.TryParse(entry.Data.GetValueOrDefault("Size"), out var size) && size == part.Size) == true;
        }

        private static void RecordImportSource(BookFile file, LocalBook source, DownloadClientItem download)
        {
            file.OriginalFilePath = source.Path;
            file.MatchProvenance ??= new MatchProvenance();
            file.MatchProvenance.ImportSourceSize = source.Size;
            file.MatchProvenance.ImportSourceModified = source.Modified;
            file.MatchProvenance.ImportSourceDownloadId = download?.DownloadId;
            file.MatchProvenance.ImportSourceClientId = download?.DownloadClientInfo?.Id;
            file.MatchProvenance.ImportConversionSources = source.GeneratedConversionSourcePaths?
                .Where(path => path.IsNotNullOrWhiteSpace())
                .Select(path => new FileInfo(path))
                .Where(info => info.Exists)
                .Select(info => new ConversionArtifactSource { Path = info.FullName, Size = info.Length, ModifiedUtcTicks = info.LastWriteTimeUtc.Ticks })
                .ToList();
        }
    }
}
