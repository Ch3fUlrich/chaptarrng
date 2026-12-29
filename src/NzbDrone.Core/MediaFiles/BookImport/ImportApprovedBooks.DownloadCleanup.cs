using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Download;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        public List<ImportResult> RecoverDownloadCleanup(DownloadClientItem download, RemoteBook remoteBook, ImportMode mode)
        {
            if (mode == ImportMode.Copy || (mode == ImportMode.Auto && download?.CanMoveFiles != true) ||
                download?.DownloadClientInfo?.Id is not > 0 || download.DownloadId.IsNullOrWhiteSpace() ||
                download.FilePaths == null || remoteBook?.Books?.Count is not > 0)
            {
                return null;
            }

            var expected = download.FilePaths.Where(path => path.IsNotNullOrWhiteSpace() &&
                (DownloadImportParts.IsAudioPath(path) || MediaFileExtensions.TextExtensions.Contains(Path.GetExtension(path))))
                .ToHashSet(PathEqualityComparer.Instance);
            if (!expected.Any(path => !File.Exists(path)))
            {
                return null;
            }

            // Source cleanup can only resume after every source is bound to a complete library file.
            var committed = new Dictionary<string, (ImportResult Result, ConversionArtifactSource Source)>(PathEqualityComparer.Instance);
            foreach (var book in remoteBook.Books.Where(book => book?.Id > 0).DistinctBy(book => book.Id))
            {
                foreach (var file in _mediaFileService.GetFilesByBook(book.Id))
                {
                    var provenance = file.MatchProvenance;
                    if (provenance?.ImportSourceClientId != download.DownloadClientInfo.Id ||
                        !string.Equals(provenance.ImportSourceDownloadId, download.DownloadId, StringComparison.OrdinalIgnoreCase) ||
                        !DownloadImportParts.HasFullLibraryFile(file))
                    {
                        continue;
                    }

                    var sources = provenance.ImportConversionSources ?? new List<ConversionArtifactSource>
                    {
                        new() { Path = file.OriginalFilePath, Size = provenance.ImportSourceSize ?? -1, ModifiedUtcTicks = provenance.ImportSourceModified?.Ticks ?? 0 }
                    };
                    foreach (var source in sources.Where(source => expected.Contains(source.Path)))
                    {
                        if (!IsRemovedOrUnchanged(source, file.Path))
                        {
                            return null;
                        }

                        var part = new LocalBook { Path = source.Path, Book = book, Author = book.Author, Edition = file.Edition, Quality = file.Quality };
                        var result = new ImportResult(new ImportDecision<LocalBook>(part)) { LibraryFile = file };
                        if (!committed.TryAdd(source.Path, (result, source)))
                        {
                            return null;
                        }
                    }
                }
            }

            if (committed.Count != expected.Count)
            {
                return null;
            }

            foreach (var (result, source) in committed.Values)
            {
                if (File.Exists(source.Path) && IsRemovedOrUnchanged(source, result.LibraryFile.Path) &&
                    !IsProtectedLibrarySource(source.Path, result.ImportDecision.Item.Author) &&
                    _mediaFileService.GetFileWithPath(source.Path) == null)
                {
                    TryDeleteCalibreSource(source.Path);
                }
            }

            return committed.Values.Select(entry => entry.Result).ToList();
        }

        private static bool IsRemovedOrUnchanged(ConversionArtifactSource source, string destination)
        {
            var info = new FileInfo(source.Path);
            return !info.Exists || (info.Length == source.Size &&
                (info.LastWriteTimeUtc.Ticks == source.ModifiedUtcTicks || UpgradeFileIdentity.IsSameFile(source.Path, destination)));
        }
    }
}
