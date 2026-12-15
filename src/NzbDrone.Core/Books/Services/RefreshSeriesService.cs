using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using NLog;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MetadataSource;

namespace NzbDrone.Core.Books
{
    public interface IRefreshSeriesService
    {
        bool RefreshSeriesInfo(int authorId, List<Series> remoteBooks, Author remoteData, bool forceBookRefresh, bool forceUpdateFileTags, DateTime? lastUpdate);
    }

    public class RefreshSeriesService : RefreshEntityServiceBase<Series, SeriesBookLink>, IRefreshSeriesService
    {
        private readonly IBookService _bookService;
        private readonly ISeriesService _seriesService;
        private readonly ISeriesBookLinkService _linkService;
        private readonly IRefreshSeriesBookLinkService _refreshLinkService;
        private readonly Logger _logger;

        public RefreshSeriesService(IBookService bookService,
                                    ISeriesService seriesService,
                                    ISeriesBookLinkService linkService,
                                    IRefreshSeriesBookLinkService refreshLinkService,
                                    Logger logger)
        : base(logger)
        {
            _bookService = bookService;
            _seriesService = seriesService;
            _linkService = linkService;
            _refreshLinkService = refreshLinkService;
            _logger = logger;
        }

        private static IEnumerable<(string Provider, string Id)> GetSupportedSeriesIdentities(Series series)
        {
            if (series == null)
            {
                yield break;
            }

            if (series.GoodreadsSeriesId.IsNotNullOrWhiteSpace())
            {
                yield return ("goodreads", series.GoodreadsSeriesId.Trim());
            }

            if (series.HardcoverSeriesId.IsNotNullOrWhiteSpace())
            {
                yield return ("hardcover", series.HardcoverSeriesId.Trim());
            }

            if (series.OpenLibrarySeriesId.IsNotNullOrWhiteSpace())
            {
                yield return ("openlibrary", series.OpenLibrarySeriesId.Trim());
            }
        }

        private static string GetSeriesIdentityKey(Series series)
        {
            var identity = GetSupportedSeriesIdentities(series).FirstOrDefault();
            return identity.Id == null ? null : $"{identity.Provider}|{identity.Id}";
        }

        private static bool HasMatchingSupportedSeriesIdentity(Series local, Series remote)
        {
            var localIdentities = GetSupportedSeriesIdentities(local).ToList();
            return GetSupportedSeriesIdentities(remote).Any(remoteIdentity => localIdentities.Any(localIdentity =>
                localIdentity.Provider == remoteIdentity.Provider &&
                localIdentity.Id.Equals(remoteIdentity.Id, StringComparison.OrdinalIgnoreCase)));
        }

        private static bool MatchesRemoteSeries(Series local, Series remote)
        {
            return local != null &&
                   remote != null &&
                   local.MediaType == remote.MediaType &&
                   local.IsOriginal &&
                   HasMatchingSupportedSeriesIdentity(local, remote);
        }

        private static string BuildBookLookupKey(BookMediaType mediaType, string providerId)
        {
            if (providerId.IsNullOrWhiteSpace())
            {
                return null;
            }

            return $"{(int)mediaType}|{providerId.Trim()}";
        }

        private static string NormalizeSeriesBookProviderId(string providerId)
        {
            if (providerId.IsNullOrWhiteSpace())
            {
                return null;
            }

            return ProviderIdHelper.Normalize(providerId.Trim(), defaultPrefix: null);
        }

        private static void AddBookLookup(Dictionary<string, List<Book>> lookup, Book book, string providerId)
        {
            var key = BuildBookLookupKey(book.MediaType, providerId);
            if (key.IsNullOrWhiteSpace())
            {
                return;
            }

            if (!lookup.TryGetValue(key, out var books))
            {
                books = new List<Book>();
                lookup[key] = books;
            }

            if (books.All(existing => existing.Id != book.Id))
            {
                books.Add(book);
            }
        }

        private static Dictionary<string, List<Book>> BuildLocalBookProviderLookup(
            IEnumerable<Book> books, Func<Book, IEnumerable<string>> getProviderIds)
        {
            var lookup = new Dictionary<string, List<Book>>(StringComparer.OrdinalIgnoreCase);
            foreach (var book in books)
            {
                foreach (var providerId in getProviderIds(book))
                {
                    AddBookLookup(lookup, book, providerId);
                }
            }

            return lookup;
        }

        private static IEnumerable<SeriesBookLink> ResolveRemoteLink(
            SeriesBookLink link, Dictionary<int, Book> booksById, Dictionary<string, List<Book>> booksByWork, BookMediaType mediaType)
        {
            if (link.BookId > 0)
            {
                if (booksById.TryGetValue(link.BookId, out var book) && book.MediaType == mediaType)
                {
                    var resolved = RefreshEntityCopy.CloneSeriesBookLink(link);
                    resolved.Book = book;
                    yield return resolved;
                }

                yield break;
            }

            // Native metadata links carry a provider work, before any local book ID exists.
            // Match work identities so a shared edition ID cannot link an unrelated work.
            var remoteBook = link.Book?.IsLoaded == true ? link.Book.Value : null;
            foreach (var providerId in BookIdentity.GetStableWorkProviderIdentityTokens(remoteBook))
            {
                if (!booksByWork.TryGetValue(BuildBookLookupKey(mediaType, providerId), out var matches))
                {
                    continue;
                }

                foreach (var book in matches)
                {
                    var resolved = RefreshEntityCopy.CloneSeriesBookLink(link);
                    resolved.Book = book;
                    resolved.BookId = book.Id;
                    yield return resolved;
                }
            }
        }

        private List<SeriesBookLink> BuildLocalSeriesLinks(Series remote, Dictionary<string, List<Book>> localBookLookup)
        {
            var result = new List<SeriesBookLink>();
            var seriesInstanceType = remote?.IsNarratorVariant == true ? "narrator_variant" : "original";

            if (remote?.SeriesBooks == null || !remote.SeriesBooks.Any())
            {
                return result;
            }

            foreach (var seriesBook in remote.SeriesBooks)
            {
                string normalizedForeignBookId;
                try
                {
                    normalizedForeignBookId = NormalizeSeriesBookProviderId(seriesBook.BookId);
                }
                catch (Exception ex)
                {
                    _logger.Debug(ex, "[SERIES] Ignoring invalid series book provider ID '{0}' for series '{1}'",
                        seriesBook.BookId,
                        remote.Title);
                    continue;
                }

                var key = BuildBookLookupKey(remote.MediaType, normalizedForeignBookId);
                if (key.IsNullOrWhiteSpace() || !localBookLookup.TryGetValue(key, out var matchingBooks))
                {
                    continue;
                }

                foreach (var matchingBook in matchingBooks.Where(b => b != null).DistinctBy(b => b.Id))
                {
                    result.Add(new SeriesBookLink
                    {
                        Position = seriesBook.Position,
                        SeriesPosition = int.TryParse(seriesBook.Position, out var pos) ? pos : 0,
                        Book = matchingBook,
                        BookId = matchingBook.Id,

                        // Null means the metadata API didn't surface a primary flag for this slot;
                        // default to true so not-yet-refreshed series keep their existing membership.
                        IsPrimary = seriesBook.IsPrimary ?? true,
                        SeriesInstanceType = seriesInstanceType
                    });
                }
            }

            return result;
        }

        private List<Series> FilterRemoteSeriesToLocalBooks(int authorId, List<Series> remoteSeries)
        {
            var booksById = (_bookService.GetBooksByAuthor(authorId) ?? new List<Book>())
                .Where(book => book != null && book.Id > 0 && book.AuthorId == authorId)
                .ToDictionary(book => book.Id);
            var booksByWork = BuildLocalBookProviderLookup(booksById.Values, BookIdentity.GetStableWorkProviderIdentityTokens);
            var booksByProviderId = BuildLocalBookProviderLookup(booksById.Values, BookIdentity.GetProviderIdentityTokens);

            var filtered = new List<Series>();
            var linkedBookCount = 0;

            foreach (var remote in remoteSeries)
            {
                var linkItems = (remote.LinkItems ?? new List<SeriesBookLink>())
                    .Where(link => link != null)
                    .SelectMany(link => ResolveRemoteLink(link, booksById, booksByWork, remote.MediaType))
                    .Concat(BuildLocalSeriesLinks(remote, booksByProviderId))
                    .DistinctBy(link => link.BookId)
                    .ToList();

                if (!linkItems.Any())
                {
                    continue;
                }

                var resolvedSeries = RefreshEntityCopy.CloneSeries(remote);
                resolvedSeries.LinkItems = linkItems;
                filtered.Add(resolvedSeries);
                linkedBookCount += linkItems.Count;
            }

            _logger.Debug("[SERIES] Filtered {0} remote series to {1} series linked to local books for authorId {2} ({3} links)",
                remoteSeries.Count,
                filtered.Count,
                authorId,
                linkedBookCount);

            return filtered;
        }

        protected override RemoteData GetRemoteData(Series local, List<Series> remote, Author data)
        {
            // FIX: Handle potential duplicates by using FirstOrDefault instead of SingleOrDefault
            // This can happen when multiple series have the same provider IDs
            var matches = remote.Where(x => MatchesRemoteSeries(local, x)).ToList();

            if (matches.Count > 1)
            {
                _logger.Debug("[SERIES-MATCH] Found {0} matches for series '{1}' (GR: {2}). Using first match.",
                    matches.Count, local.Title, local.GoodreadsSeriesId);
            }

            return new RemoteData
            {
                Entity = matches.FirstOrDefault(),
                // Metadata is now integrated into Author
            };
        }

        protected override bool ShouldDelete(Series local)
        {
            return local?.IsNarratorVariant != true;
        }

        protected override bool IsMerge(Series local, Series remote)
        {
            // Detect upstream splits: only compare when BOTH sides have the provider ID.
            // Null/empty means "data not available", not "different series".
            var localIdentities = GetSupportedSeriesIdentities(local).ToList();
            var remoteIdentities = GetSupportedSeriesIdentities(remote).ToList();
            if (HasMatchingSupportedSeriesIdentity(local, remote))
            {
                return false;
            }

            return localIdentities.Any(localIdentity => remoteIdentities.Any(remoteIdentity =>
                localIdentity.Provider == remoteIdentity.Provider &&
                !localIdentity.Id.Equals(remoteIdentity.Id, StringComparison.OrdinalIgnoreCase)));
        }

        protected override UpdateResult UpdateEntity(Series local, Series remote)
        {
            var remoteForUpdate = RefreshEntityCopy.CloneSeries(remote);
            remoteForUpdate.UseDbFieldsFrom(local);

            if (local.Equals(remoteForUpdate))
            {
                return UpdateResult.None;
            }

            local.UseMetadataFrom(remoteForUpdate);

            return UpdateResult.UpdateTags;
        }

        protected override Series GetEntityByForeignId(Series local)
        {
            foreach (var identity in GetSupportedSeriesIdentities(local))
            {
                var series = _seriesService.FindById(identity.Id, local.MediaType);
                if (series != null) return series;
            }

            return null;
        }

        protected override void SaveEntity(Series local)
        {
            // Use UpdateMany to avoid firing the book edited event
            _seriesService.UpdateMany(new List<Series> { local });
        }

        protected override void DeleteEntity(Series local, bool deleteFiles)
        {
            DeleteSeriesLinks(local, null);
        }

        private void DeleteSeriesLinks(Series local, int? authorId)
        {
            _logger.Trace($"Removing links for series {local}");
            var children = GetLocalChildren(local, null)
                .Where(link => IsInAuthorScope(link, authorId))
                .ToList();
            _linkService.DeleteMany(children);

            if (!_linkService.GetLinksBySeries(local.Id).Any())
            {
                _logger.Trace($"Series {local} has no links remaining, removing");
                _seriesService.Delete(local.Id);
            }
        }

        private static bool IsInAuthorScope(SeriesBookLink link, int? authorId)
        {
            var bookAuthorId = authorId.HasValue ? link.Book?.Value?.AuthorId : null;
            return bookAuthorId == null || bookAuthorId == authorId;
        }

        protected override List<SeriesBookLink> GetRemoteChildren(Series local, Series remote)
        {
            var result = new List<SeriesBookLink>();
            var seriesInstanceType = local?.IsNarratorVariant == true ? "narrator_variant" : "original";
            var isOriginalSeries = local?.IsNarratorVariant != true;
            var claimedBookIds = isOriginalSeries
                ? _linkService.GetClaimedBookIdsForSeriesIdentity(
                    local.MediaType, local.GoodreadsSeriesId, local.HardcoverSeriesId, local.OpenLibrarySeriesId)
                : new HashSet<int>();

            if (remote.LinkItems != null)
            {
                _logger.Trace("[SERIES-DEBUG] Using prefiltered LinkItems for series {0}", remote.Title);
                result = remote.LinkItems;

                foreach (var link in result)
                {
                    link.SeriesInstanceType = seriesInstanceType;
                }

                if (isOriginalSeries && claimedBookIds.Count > 0)
                {
                    result = result.Where(l => l != null && !claimedBookIds.Contains(l.BookId)).ToList();
                }
            }
            // Fallback for direct callers that have not prefiltered V5 SeriesBooks.
            else if (remote.SeriesBooks != null && remote.SeriesBooks.Any())
            {
                _logger.Trace("[SERIES-DEBUG] Converting {0} SeriesBooks to SeriesBookLink objects for series {1}",
                    remote.SeriesBooks.Count, remote.Title);

                foreach (var seriesBook in remote.SeriesBooks)
                {
                    var foreignBookId = seriesBook.BookId?.Trim();
                    if (foreignBookId.IsNullOrWhiteSpace())
                    {
                        continue;
                    }

                    var normalizedForeignBookId = NormalizeSeriesBookProviderId(foreignBookId);
                    var idx = normalizedForeignBookId.IndexOf(':');
                    var provider = normalizedForeignBookId.Substring(0, idx).Trim();

                    // Look up ALL local book copies by provider ID, scoped to the series media type.
                    var matchingBooks = _bookService.FindAllByProviderId(provider, normalizedForeignBookId, local.MediaType);
                    if (matchingBooks.Count == 0)
                    {
                        _logger.Trace("[SERIES-DEBUG] Could not match series book '{0}' ({1}) for series {2} ({3})",
                            seriesBook.Title, foreignBookId, remote.Title, local.MediaType);
                        continue;
                    }

                    foreach (var matchingBook in matchingBooks.DistinctBy(b => b.Id))
                    {
                        if (matchingBook == null)
                        {
                            continue;
                        }

                        // Clean separation: original series excludes any copies that are already claimed by narrator variants.
                        if (isOriginalSeries && claimedBookIds.Contains(matchingBook.Id))
                        {
                            continue;
                        }

                        var link = new SeriesBookLink
                        {
                            Position = seriesBook.Position,
                            SeriesPosition = int.TryParse(seriesBook.Position, out var pos) ? pos : 0,
                            Book = matchingBook,
                            BookId = matchingBook.Id,

                            // Null means the metadata API didn't surface a primary flag for this slot;
                            // default to true so not-yet-refreshed series keep their existing membership.
                            IsPrimary = seriesBook.IsPrimary ?? true,
                            SeriesInstanceType = seriesInstanceType
                        };

                        result.Add(link);

                        _logger.Trace("[SERIES-DEBUG] Created SeriesBookLink for book {0} at position {1}",
                            matchingBook.Id, seriesBook.Position);
                    }
                }
            }
            else
            {
                _logger.Trace("[SERIES-DEBUG] No book links found for series {0}", remote.Title);
            }

            // Defensive: dedupe remote children. Some upstream payloads contain duplicate series members
            // (or multiple provider IDs that resolve to the same local book), which would violate the
            // unique constraint on (BookId, SeriesId, SeriesInstanceType) during bulk insert.
            if (result.Count > 1)
            {
                static int GetBookId(SeriesBookLink link)
                {
                    if (link == null)
                    {
                        return 0;
                    }

                    if (link.BookId != 0)
                    {
                        return link.BookId;
                    }

                    return link.Book?.Value?.Id ?? 0;
                }

                var deduped = result
                    .Where(l => l != null)
                    .GroupBy(l => new
                    {
                        BookId = GetBookId(l),
                        InstanceType = (l.SeriesInstanceType ?? seriesInstanceType).Trim().ToLowerInvariant()
                    })
                    .Select(g =>
                    {
                        // Prefer links with a real parsed series position, then lowest position.
                        return g
                            .OrderByDescending(l => l.SeriesPosition > 0)
                            .ThenBy(l => l.SeriesPosition <= 0 ? int.MaxValue : l.SeriesPosition)
                            .First();
                    })
                    .ToList();

                if (deduped.Count != result.Count)
                {
                    _logger.Warn("[SERIES] Remote series '{0}' ({1}) contained {2} duplicate book links; deduped to {3}",
                        remote.Title,
                        local?.GoodreadsSeriesId ?? local?.AmazonSeriesAsin ?? local?.HardcoverSeriesId ?? local?.OpenLibrarySeriesId ?? local?.Id.ToString(),
                        result.Count - deduped.Count,
                        deduped.Count);
                }

                result = deduped;
            }

            return result;
        }

        protected override List<SeriesBookLink> GetLocalChildren(Series entity, List<SeriesBookLink> remoteChildren)
        {
            // Get all links for this series
            return _linkService.GetLinksBySeries(entity.Id);
        }

        protected override Tuple<SeriesBookLink, List<SeriesBookLink>> GetMatchingExistingChildren(List<SeriesBookLink> existingChildren, SeriesBookLink remote)
        {
            var existingChild = existingChildren.SingleOrDefault(x => x.BookId == remote.Book.Value.Id);
            var mergeChildren = new List<SeriesBookLink>();
            return Tuple.Create(existingChild, mergeChildren);
        }

        protected override void PrepareNewChild(SeriesBookLink child, Series entity)
        {
            child.Series = entity;
            child.SeriesId = entity.Id;

            // Ensure BookId is set from the Book object
            if (child.Book?.Value != null)
            {
                child.BookId = child.Book.Value.Id;
            }

            _logger.Trace("[SERIES-DEBUG] PrepareNewChild: SeriesId={0}, BookId={1}, Position={2}",
                child.SeriesId, child.BookId, child.Position);
        }

        protected override void PrepareExistingChild(SeriesBookLink local, SeriesBookLink remote, Series entity)
        {
            local.Series = entity;
            local.SeriesId = entity.Id;
        }

        protected override bool AreChildrenUpToDate(SeriesBookLink local, SeriesBookLink remote)
        {
            if (local == null || remote == null)
            {
                return false;
            }

            var remoteForCompare = RefreshEntityCopy.CloneSeriesBookLink(remote);
            remoteForCompare.UseDbFieldsFrom(local);
            return local.Equals(remoteForCompare);
        }

        protected override SeriesBookLink CreateChildForAdd(SeriesBookLink remoteChild, Series entity)
        {
            return RefreshEntityCopy.CloneSeriesBookLink(remoteChild);
        }

        protected override void AddChildren(List<SeriesBookLink> children)
        {
            _logger.Trace("[SERIES-DEBUG] AddChildren called with {0} SeriesBookLink records to insert", children.Count);

            if (children.Any())
            {
                foreach (var link in children.Take(5))
                {
                    _logger.Trace("[SERIES-DEBUG] Inserting link: SeriesId={0}, BookId={1}, Position={2}",
                        link.SeriesId, link.BookId, link.Position);
                }

                _linkService.InsertMany(children);
                _logger.Trace("[SERIES-DEBUG] Successfully inserted {0} SeriesBookLink records", children.Count);
            }
        }

        protected override bool RefreshChildren(SortedChildren localChildren, List<SeriesBookLink> remoteChildren, Author remoteData, bool forceChildRefresh, bool forceUpdateFileTags, DateTime? lastUpdate)
        {
            var authorId = remoteData?.Id > 0 ? remoteData.Id : (int?)null;
            var deleted = localChildren.Deleted.Where(link => IsInAuthorScope(link, authorId)).ToList();
            return _refreshLinkService.RefreshSeriesBookLinkInfo(localChildren.Added, localChildren.Updated, localChildren.Merged, deleted, localChildren.UpToDate, remoteChildren, forceUpdateFileTags);
        }

        public bool RefreshSeriesInfo(int authorId, List<Series> remoteSeries, Author remoteData, bool forceBookRefresh, bool forceUpdateFileTags, DateTime? lastUpdate)
        {
            remoteSeries ??= new List<Series>();

            _logger.Trace("[SERIES-DEBUG] RefreshSeriesInfo called for authorId {0} with {1} remote series",
                authorId, remoteSeries.Count);

            // Keep provider-backed identities that the native Series schema can resolve. Amazon-only
            // series remain excluded because they are not stable catalogue identities for this path.
            var supportedRemoteSeries = remoteSeries
                .Where(s => s != null && GetSupportedSeriesIdentities(s).Any())
                .ToList();

            if (supportedRemoteSeries.Count != remoteSeries.Count)
            {
                _logger.Debug("[SERIES] Filtered {0} remote series without a supported provider identity for authorId {1}",
                    remoteSeries.Count - supportedRemoteSeries.Count, authorId);
            }

            // Guardrail: if upstream returned no supported provider series, do not prune existing series.
            // This avoids nuking user data on transient upstream issues.
            // We still allow the migration (and future refresh passes) to clean up any invalid local rows.
            var remoteMediaTypes = supportedRemoteSeries
                .Select(s => s.MediaType)
                .Distinct()
                .ToHashSet();

            if (remoteMediaTypes.Count == 0)
            {
                _logger.Debug("[SERIES] No supported provider series returned for authorId {0}; skipping refresh", authorId);
                return false;
            }

            // Defensive: prevent duplicate inserts if the metadata payload contains duplicates.
            var providerBackedRemoteSeries = supportedRemoteSeries
                .GroupBy(s => $"{(int)s.MediaType}|{GetSeriesIdentityKey(s)}",
                    StringComparer.OrdinalIgnoreCase)
                .Select(g => g.First())
                .ToList();

            if (providerBackedRemoteSeries.Count != supportedRemoteSeries.Count)
            {
                _logger.Warn("[SERIES] Metadata payload contained {0} duplicate series entries for authorId {1}; ignoring duplicates",
                    supportedRemoteSeries.Count - providerBackedRemoteSeries.Count, authorId);
            }

            providerBackedRemoteSeries = FilterRemoteSeriesToLocalBooks(authorId, providerBackedRemoteSeries);
            if (providerBackedRemoteSeries.Count == 0)
            {
                _logger.Debug("[SERIES] No supported provider series could be linked to local books for authorId {0}; skipping refresh", authorId);
                return false;
            }

            var updated = false;

            // Discover existing series via:
            // 1) author-linked series (SeriesBookLink -> Book -> AuthorId)
            // 2) provider ID lookup (so linkless-but-persisted series can still be repaired)
            var existingByAuthor = _seriesService.GetByAuthorId(authorId);

            var existingBySeries = providerBackedRemoteSeries
                .GroupBy(s => s.MediaType)
                .SelectMany(g => _seriesService.FindById(
                    g.SelectMany(GetSupportedSeriesIdentities)
                        .Select(identity => identity.Id)
                        .Distinct(StringComparer.OrdinalIgnoreCase)
                        .ToList(),
                    g.Key))
                .ToList();

            var existing = existingByAuthor
                .Concat(existingBySeries)
                .Where(s => s != null && s.IsOriginal)
                .GroupBy(s => s.Id)
                .Select(g => g.First())
                .ToList();

            var toAdd = providerBackedRemoteSeries
                .Where(remote => !existing.Any(local => MatchesRemoteSeries(local, remote)))
                .ToList();

            if (toAdd.Any())
            {
                _seriesService.InsertMany(toAdd);
            }

            // Refresh ALL existing + newly added series through the base-class path.
            // - Matched originals get metadata + link reconciliation
            // - Unmatched narrator variants are preserved via ShouldDelete=false
            // - Legacy provider-id-less originals (if any slip through) are deleted via ShouldDelete=true
            var all = existing
                .Concat(toAdd)
                .Where(s => s != null && s.IsOriginal && remoteMediaTypes.Contains(s.MediaType))
                .GroupBy(s => s.Id)
                .Select(g => g.First())
                .ToList();

            // The caller's provider snapshot may not have a database author ID.
            var authorScope = remoteData?.Id == authorId ? remoteData : new Author { Id = authorId };
            foreach (var item in all)
            {
                if (!providerBackedRemoteSeries.Any(remote => MatchesRemoteSeries(item, remote)))
                {
                    DeleteSeriesLinks(item, authorId);
                    continue;
                }

                updated |= RefreshEntityInfo(item, providerBackedRemoteSeries, authorScope, forceBookRefresh, forceUpdateFileTags, lastUpdate);
            }

            try
            {
                _bookService.ResyncDenormalizedSeriesFields(authorId);
            }
            catch (Exception ex) when (ex is not OperationCanceledException && ex is not OutOfMemoryException)
            {
                _logger.Warn(ex, "[SERIES] Failed to repair denormalized series fields for authorId {0}", authorId);
            }

            return updated;
        }
    }
}
