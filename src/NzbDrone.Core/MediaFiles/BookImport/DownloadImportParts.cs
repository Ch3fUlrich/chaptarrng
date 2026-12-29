using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NzbDrone.Common;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Download;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    internal static class DownloadImportParts
    {
        internal static bool HasFailedSibling(IEnumerable<ImportResult> results, IReadOnlyCollection<int> bookIds) =>
            results.Any(result => result.Result != ImportResultType.Imported &&
                                  result.ImportDecision.Item?.Book is { } book && bookIds.Contains(book.Id));

        internal static bool AreComplete(IReadOnlyCollection<ImportResult> results, DownloadClientItem download)
        {
            var audio = results.Where(result => IsAudioPart(result.ImportDecision.Item)).ToList();
            return !HasFailedSibling(results, audio.Where(result => result.ImportDecision.Item.Book != null)
                       .Select(result => result.ImportDecision.Item.Book.Id).ToHashSet()) &&
                   audio.All(result => result.Result == ImportResultType.Imported && HasFullLibraryFile(result.LibraryFile)) &&
                   CoversAudioPaths(download, audio);
        }

        internal static bool CoversAudioPaths(DownloadClientItem download, IEnumerable<ImportResult> results)
        {
            var expected = download?.FilePaths?.Where(IsAudioPath).ToList();
            if (expected == null || expected.Count == 0)
            {
                return true;
            }

            var imported = results.SelectMany(result => GetImportedSourcePaths(result.ImportDecision.Item))
                .ToHashSet(PathEqualityComparer.Instance);
            return expected.All(imported.Contains);
        }

        internal static bool IsAudioPart(LocalBook part) =>
            part != null && (part.Book?.MediaType == BookMediaType.Audiobook || IsAudioPath(part.Path));

        internal static bool IsAudioPath(string path) =>
            path.IsNotNullOrWhiteSpace() && MediaFileExtensions.AudioExtensions.Contains(Path.GetExtension(path)) &&
            !string.Equals(Path.GetFileNameWithoutExtension(path), "sample", StringComparison.OrdinalIgnoreCase);

        internal static bool HasFullLibraryFile(BookFile file)
        {
            if (file == null)
            {
                return true;
            }

            var info = new FileInfo(file.Path);
            return info.Exists && info.Length == file.Size;
        }

        internal static IEnumerable<string> GetImportedSourcePaths(LocalBook item)
        {
            if (item == null)
            {
                yield break;
            }

            if (item.Path.IsNotNullOrWhiteSpace())
            {
                yield return item.Path;
            }

            if (item.GeneratedConversionSourcePaths == null)
            {
                yield break;
            }

            foreach (var path in item.GeneratedConversionSourcePaths.Where(p => p.IsNotNullOrWhiteSpace()))
            {
                yield return path;
            }
        }

    }
}
