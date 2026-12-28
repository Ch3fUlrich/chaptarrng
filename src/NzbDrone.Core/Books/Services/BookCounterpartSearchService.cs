using System;
using System.Collections.Generic;
using System.Linq;

namespace NzbDrone.Core.Books
{
    public sealed class BookCounterpartSearchResult
    {
        public List<int> BookIds { get; set; } = new List<int>();
        public int SkippedBookCount { get; set; }
    }

    public interface IBookCounterpartSearchService
    {
        BookCounterpartSearchResult Resolve(IEnumerable<int> bookIds);
    }

    public class BookCounterpartSearchService : IBookCounterpartSearchService
    {
        private readonly IBookService _books;

        public BookCounterpartSearchService(IBookService books)
        {
            _books = books;
        }

        public BookCounterpartSearchResult Resolve(IEnumerable<int> bookIds)
        {
            var requestedIds = bookIds?.Where(id => id > 0).Distinct().ToList() ?? new List<int>();
            if (requestedIds.Count == 0)
            {
                return new BookCounterpartSearchResult();
            }

            var sourceBooks = _books.GetExistingBooks(requestedIds)
                .Where(book => book?.Id > 0)
                .GroupBy(book => book.Id)
                .Select(group => group.First())
                .ToList();
            var candidateIdsByLookup = new Dictionary<string, HashSet<int>>(StringComparer.OrdinalIgnoreCase);
            var counterpartIds = new HashSet<int>();
            var matchedSourceCount = 0;

            foreach (var sourceBook in sourceBooks)
            {
                var targetMediaType = sourceBook.MediaType == BookMediaType.Ebook
                    ? BookMediaType.Audiobook
                    : BookMediaType.Ebook;
                var candidateIds = new HashSet<int>();

                foreach (var providerId in BookEditionIdentity.GetCanonicalWorkProviderIds(sourceBook))
                {
                    var separator = providerId.IndexOf(':');
                    if (separator <= 0 || separator == providerId.Length - 1)
                    {
                        continue;
                    }

                    var provider = providerId.Substring(0, separator);
                    var cacheKey = $"{(int)targetMediaType}:{providerId}";
                    if (!candidateIdsByLookup.TryGetValue(cacheKey, out var candidates))
                    {
                        candidates = (_books.FindAllByWorkProviderId(provider, providerId, targetMediaType) ?? new List<Book>())
                            .Where(book => book?.Id > 0 && book.MediaType == targetMediaType)
                            .Select(book => book.Id)
                            .ToHashSet();
                        candidateIdsByLookup[cacheKey] = candidates;
                    }

                    candidateIds.UnionWith(candidates);
                }

                if (candidateIds.Count == 1)
                {
                    matchedSourceCount++;
                    counterpartIds.UnionWith(candidateIds);
                }
            }

            return new BookCounterpartSearchResult
            {
                BookIds = counterpartIds.OrderBy(id => id).ToList(),
                SkippedBookCount = Math.Max(0, requestedIds.Count - matchedSourceCount)
            };
        }
    }
}
