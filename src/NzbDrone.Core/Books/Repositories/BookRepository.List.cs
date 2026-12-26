using System;
using System.Collections.Generic;
using System.Linq;
using System.Linq.Expressions;
using Dapper;
using NzbDrone.Core.Datastore;

namespace NzbDrone.Core.Books
{
    public sealed class BookListRow
    {
        public int Id { get; set; }
        public int AuthorId { get; set; }
        public BookMediaType MediaType { get; set; }
        public bool AudiobookMonitored { get; set; }
        public bool EbookMonitored { get; set; }
        public bool HasFiles { get; set; }

        public bool IsMonitored() => MediaType == BookMediaType.Audiobook ? AudiobookMonitored : EbookMonitored;
    }

    public partial interface IBookRepository
    {
        List<BookListRow> GetDisplayListRows(int? authorId, BookMediaType? mediaType, bool includeFilePresence) => throw new NotImplementedException();
        List<BookListRow> GetProviderRouteRows(string provider, string providerId) => throw new NotImplementedException();
        List<BookListRow> GetRequestedListRows(List<int> ids) => throw new NotImplementedException();
        IEnumerable<Book> ReadBookRouteCandidates() => throw new NotImplementedException();
    }

    public partial class BookRepository
    {
        public List<BookListRow> GetDisplayListRows(int? authorId, BookMediaType? mediaType, bool includeFilePresence)
        {
            // Joining Authors in SQL would let PostgreSQL return the rows in another order.
            var authorIds = authorId.HasValue ? null : _database.Query<int>("SELECT \"Id\" FROM \"Authors\"").ToHashSet();
            var builder = Builder();
            if (authorId.HasValue)
            {
                builder.Where<Book>(book => book.AuthorId == authorId.Value);
            }

            if (!authorId.HasValue && mediaType.HasValue)
            {
                builder.Where<Book>(book => book.MediaType == mediaType.Value);
            }

            if (includeFilePresence)
            {
                builder.Select("""
                    EXISTS (SELECT 1 FROM "Editions" e JOIN "BookFiles" f ON f."EditionId" = e."Id"
                        WHERE e."BookId" = "Books"."Id") AS "HasFiles"
                    """);
            }

            // The author path filters its media type in memory: a media predicate in SQL
            // could switch indexes and reorder the rows.
            var rows = QueryListRows(builder);
            return (authorId.HasValue
                ? rows.Where(row => !mediaType.HasValue || row.MediaType == mediaType.Value)
                : rows.Where(row => authorIds.Contains(row.AuthorId))).ToList();
        }

        public List<BookListRow> GetRequestedListRows(List<int> ids)
        {
            // Match BasicRepository.FindMany's SQLite batch boundaries and query order.
            var batchSize = _database.DatabaseType == DatabaseType.SQLite ? SqliteVariableLimit.MaxParameters : Math.Max(ids.Count, 1);
            return ids.Chunk(batchSize)
                .SelectMany(batch => QueryListRows(Builder().Where<Book>(book => Enumerable.Contains(batch, book.Id))))
                .ToList();
        }

        public List<BookListRow> GetProviderRouteRows(string provider, string providerId)
        {
            return QueryListRows(Builder().Where(BookRouteProviderFilter(provider, providerId))).ToList();
        }

        private static Expression<Func<Book, bool>> BookRouteProviderFilter(string provider, string providerId)
        {
            return provider switch
            {
                "hc" => book => book.HardcoverBookId == providerId,
                "gr" => book => book.GoodreadsBookId == providerId || book.GoodreadsWorkId == providerId,
                _ => throw new ArgumentOutOfRangeException(nameof(provider))
            };
        }

        private IEnumerable<BookListRow> QueryListRows(SqlBuilder builder)
        {
            var sql = builder.Select("""
                "Books"."Id", "Books"."AuthorId", "Books"."MediaType", "Books"."AudiobookMonitored", "Books"."EbookMonitored"
                """)
                .AddSelectTemplate(typeof(Book));
            return _database.Query<BookListRow>(sql.RawSql, sql.Parameters);
        }

        public IEnumerable<Book> ReadBookRouteCandidates()
        {
            // Compare slugs and canonical provider IDs in .NET so both databases use the
            // same ordinal case folding. Only fields used by route selection cross the wire.
            using var connection = _database.OpenConnection();
            foreach (var candidate in connection.Query<Book>("""
                SELECT "Id", "Title", "TitleSlug", "MediaType", "AudiobookMonitored", "EbookMonitored",
                       "HardcoverBookId", "GoodreadsWorkId", "OpenLibraryWorkId"
                FROM "Books"
                """, buffered: false))
            {
                yield return candidate;
            }
        }
    }
}
