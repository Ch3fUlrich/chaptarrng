using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Chaptarr.Api.V1.MediaTypes;
using Chaptarr.Http.Middleware;
using NzbDrone.Core.AuthorStats;
using NzbDrone.Core.Books;

namespace Chaptarr.Api.V1.Books
{
    public partial class BookController
    {
        private IEnumerable<BookResource> GetGeneralList(string mediaType, bool? monitored, string include, int? offset, int? limit)
        {
            var scope = MediaTypeParameterParser.ParseOptional(mediaType);
            var normalizedMediaType = scope.HasValue ? MediaTypeParameterParser.ToApiValue(scope.Value) : null;
            var paging = BookListPaging.IsRequested(offset, limit);
            var includeAuthor = IncludeRequested(include, "author");
            var includeOverview = IncludeRequested(include, "overview");
            var includeLinks = HttpContext?.GetReadarrFacadeContext()?.IsBookshelfCompatibility == true ||
                IncludeRequested(include, "links");

            var rows = scope.HasValue || monitored.HasValue || paging
                ? _bookService.GetDisplayListRows(null, scope, includeFilePresence: false)
                : null;
            var unfilteredIds = rows == null ? _bookService.GetGeneralListIds() : null;
            var stats = BuildBookStatisticsById(GetAuthorStatistics(normalizedMediaType));
            var ids = unfilteredIds ?? rows.Where(row => monitored != true || row.IsMonitored() ||
                (stats.TryGetValue(row.Id, out var bookStats) && bookStats?.BookFileCount > 0))
                .Select(row => row.Id).ToList();

            if (paging)
            {
                Response.Headers["X-Total-Count"] = ids.Count.ToString(CultureInfo.InvariantCulture);
                ids = BookListPaging.Slice(ids, offset, limit, id => id);
            }

            return StreamBookResources(ids, batch => MapGeneralListChunk(batch, includeAuthor, stats, includeOverview, includeLinks));
        }

        private IEnumerable<BookResource> GetAuthorList(int authorId, string mediaType, bool monitored)
        {
            var scope = MediaTypeParameterParser.ParseOptional(mediaType);
            var ids = _bookService.GetDisplayListRows(authorId, scope, includeFilePresence: monitored)
                .Where(row => !monitored || row.IsMonitored() || row.HasFiles)
                .Select(row => row.Id).ToList();
            var author = _authorService.GetAuthor(authorId);
            var stats = BuildBookStatisticsById(GetAuthorStatistics());
            var legacy = HttpContext?.GetReadarrFacadeContext()?.IsBookshelfCompatibility == true && _bookshelfLegacyIdentityMapService != null;

            return StreamBookResources(ids, batch =>
            {
                var books = batch.Chunk(GeneralListChunkSize)
                    .SelectMany(chunk => _bookService.GetAuthorDisplayChunk(chunk.ToList())).ToList();
                foreach (var book in books)
                {
                    book.Author = author;
                }

                var resources = MapRichListChunk(books, stats);
                if (legacy)
                {
                    // The author endpoint historically used the response ID for narrator
                    // lookup even when it had been projected to a legacy work ID.
                    var editions = _editionService.GetEditionsByBook(resources.Select(resource => resource.Id))
                        .Where(edition => edition?.Book?.AuthorId == authorId)
                        .ToLookup(edition => edition.BookId);
                    foreach (var resource in resources)
                    {
                        if (editions.Contains(resource.Id))
                        {
                            resource.AvailableNarrators = BookResourceMapper.GetAvailableNarrators(editions[resource.Id]);
                        }
                    }
                }

                return resources;
            });
        }

        private IEnumerable<BookResource> GetTitleSlugList(string titleSlug, string mediaType, bool monitored)
        {
            var facade = HttpContext.GetReadarrFacadeContext();
            var scope = MediaTypeParameterParser.ParseOptional(mediaType);
            if (facade != null && titleSlug.All(char.IsDigit))
            {
                var provider = facade.IsGoodreads ? "gr" : "hc";
                var providerId = provider + ":" + titleSlug.Trim();
                var matches = _bookService.GetProviderRouteRows(provider, providerId, scope);
                if (matches.Count > 0)
                {
                    var ids = matches.Where(row => !monitored || row.IsMonitored()).Select(row => row.Id).OrderBy(id => id).ToList();
                    return StreamRichList(ids);
                }
            }

            var match = ResolveBookRouteToken(titleSlug, mediaType);
            var books = match != null && (!monitored || IsMonitoredOrHasEditionFiles(match))
                ? new List<Book> { match }
                : new List<Book>();
            return MapToResource(books, false);
        }

        private IEnumerable<BookResource> StreamRichList(List<int> ids)
        {
            var stats = BuildBookStatisticsById(GetAuthorStatistics());
            return StreamBookResources(ids, batch =>
            {
                var books = batch.Chunk(GeneralListChunkSize)
                    .SelectMany(chunk => _bookService.GetExistingBooks(chunk)).ToList();
                return MapRichListChunk(books, stats);
            });
        }

        private List<BookResource> MapRichListChunk(List<Book> books, IReadOnlyDictionary<int, BookStatistics> stats)
        {
            return MapToResource(books, false, stats, includeOverview: true, includeLinks: true, warnFacadeIdentityGaps: false);
        }

        private static bool IsMonitoredOrHasEditionFiles(Book book)
        {
            return book.IsMonitored() || book.Editions?.Any(edition => edition.BookFiles?.Any() == true) == true;
        }
    }
}
