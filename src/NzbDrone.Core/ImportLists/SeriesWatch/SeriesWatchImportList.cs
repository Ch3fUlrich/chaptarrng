using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using FluentValidation.Results;
using Newtonsoft.Json.Linq;
using NLog;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.ImportLists.Goodreads;
using NzbDrone.Core.MetadataSource;
using NzbDrone.Core.MetadataSource.Goodreads;
using NzbDrone.Core.MetadataSource.Hardcover;
using NzbDrone.Core.Parser;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Validation;

namespace NzbDrone.Core.ImportLists.SeriesWatch
{
    public class SeriesWatchImportList : ImportListBase<SeriesWatchImportListSettings>
    {
        private const int HardcoverPageSize = 100;
        private const int MaximumPages = 1000;

        private const string HardcoverSeriesQuery = @"
query ChaptarrSeriesWatch($series_id: Int!, $limit: Int!, $offset: Int!) {
  series(where: { id: { _eq: $series_id } }, limit: 1) {
    id
    books_count
    primary_books_count
    book_series(limit: $limit, offset: $offset, order_by: { position: asc }) {
      featured
      position
      book {
        id
        title
        contributions {
          contribution
          author { id name }
        }
      }
    }
  }
}";

        private readonly IProvideSeriesInfo _goodreadsSeriesInfo;
        private readonly IHardcoverMetadataProxy _hardcoverMetadataProxy;

        public override string Name => "Series Watch";
        public override ImportListType ListType => ImportListType.Other;
        public override TimeSpan MinRefreshInterval => TimeSpan.FromHours(12);

        public SeriesWatchImportList(
            IProvideSeriesInfo goodreadsSeriesInfo,
            IHardcoverMetadataProxy hardcoverMetadataProxy,
            IImportListStatusService importListStatusService,
            IConfigService configService,
            IParsingService parsingService,
            Logger logger)
            : base(importListStatusService, configService, parsingService, logger)
        {
            _goodreadsSeriesInfo = goodreadsSeriesInfo;
            _hardcoverMetadataProxy = hardcoverMetadataProxy;
        }

        public override IList<ImportListItemInfo> Fetch()
        {
            try
            {
                var result = CleanupListItems(GetItems());
                _importListStatusService.RecordSuccess(Definition.Id);
                return result;
            }
            catch
            {
                _importListStatusService.RecordFailure(Definition.Id);
                throw;
            }
        }

        protected override void Test(List<ValidationFailure> failures)
        {
            try
            {
                ValidateFirstPage();
            }
            catch (Exception ex)
            {
                _logger.Warn(ex, "Unable to validate series watch provider data");
                failures.Add(NzbDroneValidationFailure.ForMessage(nameof(Settings.ProviderId), "Could not get series data", "server.message.m4c93d9a5340f"));
            }
        }

        private List<ImportListItemInfo> GetItems()
        {
            var (provider, seriesId) = ParseProviderId(Settings.ProviderId);
            ParseMediaType(Settings.MediaType);

            if (provider == "gr")
            {
                return GetGoodreadsItems(seriesId);
            }

            return GetHardcoverItems(seriesId);
        }

        private void ValidateFirstPage()
        {
            var (provider, seriesId) = ParseProviderId(Settings.ProviderId);
            ParseMediaType(Settings.MediaType);

            if (provider == "gr")
            {
                var series = _goodreadsSeriesInfo.GetSeriesInfo(seriesId, page: 1, useCache: false);
                if (series == null || series.Works == null)
                {
                    throw new InvalidOperationException("Goodreads returned incomplete series data");
                }

                var firstPageSeen = new HashSet<long>();
                foreach (var work in series.Works)
                {
                    ValidateGoodreadsMember(work);
                    if (!firstPageSeen.Add(work.Id))
                    {
                        throw new InvalidOperationException("Goodreads series pagination returned a duplicate member");
                    }
                }

                return;
            }

            var data = GetHardcoverPage(seriesId, 0);
            var (pageRows, totalBooks, expectedMembers) = ParseHardcoverPage(data, seriesId);
            if (pageRows.Count != Math.Min(totalBooks, HardcoverPageSize))
            {
                throw new InvalidOperationException("Hardcover returned an incomplete first page of series members");
            }

            var seen = new HashSet<int>();
            foreach (var token in pageRows)
            {
                var item = ParseHardcoverMember((JObject)token);
                if (item == null)
                {
                    continue;
                }

                var id = int.Parse(item.BookProviderId.Substring("hc:".Length), CultureInfo.InvariantCulture);
                if (!seen.Add(id))
                {
                    throw new InvalidOperationException("Hardcover series pagination returned a duplicate member");
                }
            }

            if (totalBooks <= HardcoverPageSize && seen.Count != expectedMembers)
            {
                throw new InvalidOperationException("Hardcover series pagination did not return every expected member");
            }
        }

        private List<ImportListItemInfo> GetGoodreadsItems(int seriesId)
        {
            var result = new List<ImportListItemInfo>();
            var seen = new HashSet<long>();

            for (var page = 1; page <= MaximumPages; page++)
            {
                var series = _goodreadsSeriesInfo.GetSeriesInfo(seriesId, page, useCache: false);
                if (series == null || series.Works == null)
                {
                    throw new InvalidOperationException("Goodreads returned incomplete series data");
                }

                if (series.Works.Count == 0)
                {
                    return result;
                }

                foreach (var work in series.Works)
                {
                    ValidateGoodreadsMember(work);

                    if (!seen.Add(work.Id))
                    {
                        throw new InvalidOperationException("Goodreads series pagination returned a duplicate member");
                    }

                    result.Add(new ImportListItemInfo
                    {
                        BookProviderId = $"gr:{work.Id}",
                        EditionProviderId = $"gr:{work.BestBook.Id}",
                        Book = work.OriginalTitle,
                        AuthorProviderId = $"gr:{work.BestBook.AuthorId}",
                        Author = work.BestBook.AuthorName
                    });
                }
            }

            throw new InvalidOperationException("Goodreads series pagination exceeded the safety limit");
        }

        private List<ImportListItemInfo> GetHardcoverItems(int seriesId)
        {
            var result = new List<ImportListItemInfo>();
            var seen = new HashSet<int>();
            int? expectedMembers = null;
            int? expectedBooks = null;
            var fetchedBooks = 0;
            var offset = 0;

            for (var page = 0; page < MaximumPages; page++)
            {
                var data = GetHardcoverPage(seriesId, offset);
                var (pageRows, totalBooks, memberCount) = ParseHardcoverPage(data, seriesId);
                if (expectedMembers.HasValue && expectedMembers.Value != memberCount)
                {
                    throw new InvalidOperationException("Hardcover series membership count changed during pagination");
                }

                if (expectedBooks.HasValue && expectedBooks.Value != totalBooks)
                {
                    throw new InvalidOperationException("Hardcover series total count changed during pagination");
                }

                expectedMembers = memberCount;
                expectedBooks = totalBooks;
                fetchedBooks += pageRows.Count;
                if (fetchedBooks > totalBooks)
                {
                    throw new InvalidOperationException("Hardcover returned more series members than expected");
                }

                foreach (var token in pageRows)
                {
                    var item = ParseHardcoverMember((JObject)token);
                    if (item == null)
                    {
                        continue;
                    }

                    var bookId = int.Parse(item.BookProviderId.Substring("hc:".Length), CultureInfo.InvariantCulture);
                    if (!seen.Add(bookId))
                    {
                        throw new InvalidOperationException("Hardcover series pagination returned a duplicate member");
                    }

                    result.Add(item);
                }

                offset += pageRows.Count;
                if (fetchedBooks == totalBooks)
                {
                    if (result.Count != memberCount)
                    {
                        throw new InvalidOperationException("Hardcover series pagination did not return every expected member");
                    }

                    return result;
                }

                if (pageRows.Count < HardcoverPageSize)
                {
                    throw new InvalidOperationException("Hardcover series pagination ended before every expected member was returned");
                }
            }

            throw new InvalidOperationException("Hardcover series pagination exceeded the safety limit");
        }

        private (JArray pageRows, int totalBooks, int expectedMembers) ParseHardcoverPage(JObject data, int seriesId)
        {
            var seriesRows = data?["series"] as JArray;
            if (seriesRows == null || seriesRows.Count != 1 || GetPositiveInt(seriesRows[0]?["id"]) != seriesId)
            {
                throw new InvalidOperationException("Hardcover returned incomplete series identity data");
            }

            var series = seriesRows[0];
            var totalBooks = GetNonNegativeInt(series["books_count"]);
            var primaryBooks = GetNonNegativeInt(series["primary_books_count"]);
            var pageRows = series["book_series"] as JArray;
            if (!totalBooks.HasValue ||
                !primaryBooks.HasValue ||
                primaryBooks.Value > totalBooks.Value ||
                pageRows == null ||
                pageRows.Count > HardcoverPageSize ||
                pageRows.Any(row => row is not JObject))
            {
                throw new InvalidOperationException("Hardcover returned incomplete series membership data");
            }

            return (pageRows, totalBooks.Value, Settings.IncludeExtras ? totalBooks.Value : primaryBooks.Value);
        }

        private ImportListItemInfo ParseHardcoverMember(JObject row)
        {
            var featured = row["featured"]?.Type == JTokenType.Boolean ? (bool)row["featured"] : (bool?)null;
            if (!Settings.IncludeExtras && !featured.HasValue)
            {
                throw new InvalidOperationException("Hardcover did not classify a series member as primary or extra");
            }

            if (!Settings.IncludeExtras && featured != true)
            {
                return null;
            }

            var book = row["book"] as JObject;
            var bookId = GetPositiveInt(book?["id"]);
            var title = book?["title"]?.ToString();
            var author = GetPrimaryAuthor(book?["contributions"] as JArray);
            if (bookId <= 0 || title.IsNullOrWhiteSpace() || author.id <= 0 || author.name.IsNullOrWhiteSpace())
            {
                throw new InvalidOperationException("Hardcover returned a series member without stable book or author identity");
            }

            return new ImportListItemInfo
            {
                BookProviderId = $"hc:{bookId}",
                Book = title,
                AuthorProviderId = $"hc:{author.id}",
                Author = author.name
            };
        }

        private static void ValidateGoodreadsMember(WorkResource work)
        {
            if (work?.BestBook == null || work.Id <= 0 || work.BestBook.AuthorId <= 0 ||
                work.BestBook.Id <= 0 || work.BestBook.AuthorName.IsNullOrWhiteSpace())
            {
                throw new InvalidOperationException("Goodreads returned a series member without stable work, edition, or author identity");
            }
        }

        private JObject GetHardcoverPage(int seriesId, int offset)
        {
            return _hardcoverMetadataProxy.ExecuteSearchGraphQl(
                "ChaptarrSeriesWatch",
                HardcoverSeriesQuery,
                new JObject
                {
                    ["series_id"] = seriesId,
                    ["limit"] = HardcoverPageSize,
                    ["offset"] = offset
                });
        }

        private static (int id, string name) GetPrimaryAuthor(JArray contributions)
        {
            var candidates = (contributions ?? new JArray())
                .OfType<JObject>()
                .Select(row => new
                {
                    Role = row["contribution"]?.ToString(),
                    Author = row["author"] as JObject
                })
                .Where(row => row.Author != null)
                .Where(row => string.IsNullOrWhiteSpace(row.Role) ||
                              string.Equals(row.Role, "author", StringComparison.OrdinalIgnoreCase) ||
                              string.Equals(row.Role, "author/narrator", StringComparison.OrdinalIgnoreCase));

            foreach (var row in candidates)
            {
                var id = GetPositiveInt(row.Author["id"]);
                var name = row.Author["name"]?.ToString();
                if (id > 0 && name.IsNotNullOrWhiteSpace())
                {
                    return (id, name);
                }
            }

            return (0, null);
        }

        private static (string provider, int id) ParseProviderId(string providerId)
        {
            var parts = providerId?.Trim().Split(':');
            if (parts?.Length != 2 ||
                !(parts[0].Equals("hc", StringComparison.OrdinalIgnoreCase) || parts[0].Equals("gr", StringComparison.OrdinalIgnoreCase)) ||
                !int.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out var id) ||
                id <= 0)
            {
                throw new InvalidOperationException("Series watch provider ID is invalid");
            }

            return (parts[0].ToLowerInvariant(), id);
        }

        private static string ParseMediaType(string mediaType)
        {
            if (string.Equals(mediaType, "ebook", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(mediaType, "audiobook", StringComparison.OrdinalIgnoreCase))
            {
                return mediaType.ToLowerInvariant();
            }

            throw new InvalidOperationException("Series watch media type is invalid");
        }

        private static int GetPositiveInt(JToken token)
        {
            return int.TryParse(token?.ToString(), NumberStyles.None, CultureInfo.InvariantCulture, out var value) && value > 0
                ? value
                : 0;
        }

        private static int? GetNonNegativeInt(JToken token)
        {
            return int.TryParse(token?.ToString(), NumberStyles.None, CultureInfo.InvariantCulture, out var value) && value >= 0
                ? value
                : null;
        }
    }
}
