using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.MediaFiles;

namespace NzbDrone.Core.Download
{
    internal sealed class AudiobookShelfAudience(
        IReadOnlyList<AudiobookShelfDecision> shelves,
        int? kidsTag,
        Regex kidsGenrePattern,
        Regex kidsTitlePattern,
        IMediaFileService mediaFiles)
    {
        private readonly ConcurrentDictionary<int, string> _authorFileAudience = new();

        public List<AudiobookShelfDecision> GetBookShelves(IReadOnlyCollection<BookFile> files)
        {
            return (files ?? Array.Empty<BookFile>())
                .Where(file => string.Equals(file?.MediaType, "audiobook", StringComparison.OrdinalIgnoreCase))
                .Select(file => FindShelf(file.Path))
                .Where(shelf => shelf != null)
                .DistinctBy(shelf => shelf.Shelf.Id)
                .Take(2)
                .ToList();
        }

        public string Decide(Book book, Author author, AudiobookShelfDecision existing)
        {
            if (kidsTag is int id && (author?.Tags?.Contains(id) == true || author?.AudiobookTags?.Contains(id) == true))
            {
                return "kids";
            }

            try
            {
                if (book.Genres?.Any(genre => Matches(kidsGenrePattern, genre)) == true ||
                    Matches(kidsTitlePattern, book.Title) || Matches(kidsTitlePattern, book.SeriesName))
                {
                    return "kids";
                }
            }
            catch (RegexMatchTimeoutException)
            {
                return "?";
            }

            if (existing != null)
            {
                return existing.Audience;
            }

            if (book.Genres?.Any(genre => genre?.Trim() is { } value &&
                (value.Equals("Adult", StringComparison.OrdinalIgnoreCase) ||
                 value.Equals("Adult Fiction", StringComparison.OrdinalIgnoreCase) ||
                 value.Equals("Erotica", StringComparison.OrdinalIgnoreCase))) == true)
            {
                return "adult";
            }

            if (author?.Id > 0 && _authorFileAudience.GetOrAdd(author.Id, GetAuthorFileAudience) is { Length: > 0 } audience)
            {
                return audience;
            }

            var root = author?.AudiobookRootFolderPath;
            return AudiobookShelfRouting.IsUsablePath(root)
                ? shelves.FirstOrDefault(shelf => shelf.Shelf.Path.PathEquals(root))?.Audience ?? "?"
                : "?";
        }

        private string GetAuthorFileAudience(int authorId)
        {
            var files = mediaFiles?.GetMappedFilePathEvidenceByAuthor(authorId, "audiobook");
            if (files?.Count > 0)
            {
                var audiences = files.Select(file => FindShelf(file.Path)?.Audience ?? "?").Distinct().Take(2).ToList();
                return audiences.Count == 1 ? audiences[0] : "?";
            }

            return string.Empty;
        }

        private AudiobookShelfDecision FindShelf(string path)
        {
            return AudiobookShelfRouting.IsUsablePath(path)
                ? shelves.FirstOrDefault(shelf => shelf.Shelf.Path.IsParentPath(path))
                : null;
        }

        private static bool Matches(Regex pattern, string value) => pattern != null && value != null && pattern.IsMatch(value);
    }
}
