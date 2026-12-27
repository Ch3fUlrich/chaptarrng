using System;
using System.IO;
using System.Linq;
using Dapper;
using Microsoft.Data.Sqlite;
using Npgsql;
using NUnit.Framework;
using NzbDrone.Common.Messaging;
using NzbDrone.Core.Books;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.Books
{
    [TestFixture]
    public class BookListQueriesFixture
    {
        private sealed class StubEventAggregator : IEventAggregator
        {
            public void PublishEvent<TEvent>(TEvent @event)
                where TEvent : class, IEvent
            {
            }
        }

        [OneTimeSetUp]
        public void OneTimeSetUp()
        {
            if (TableMapping.Mapper.TableMap.Count == 0)
            {
                TableMapping.Map();
            }
        }

        [TestCase(BookMediaType.Audiobook, new[] { 1 })]
        [TestCase(BookMediaType.Ebook, new[] { 2 })]
        public void book_list_editions_should_be_the_monitored_editions_of_the_requested_media_type(BookMediaType mediaType, int[] expectedEditionIds)
        {
            WithDatabase(database =>
            {
                var repository = new EditionRepository(database, new StubEventAggregator());

                var editions = repository.GetMonitoredEditionsForBookList(mediaType);

                Assert.That(editions.Select(e => e.Id).OrderBy(id => id), Is.EqualTo(expectedEditionIds));
            });
        }

        [Test]
        public void book_list_editions_without_media_type_should_include_both_media_types()
        {
            WithDatabase(database =>
            {
                var repository = new EditionRepository(database, new StubEventAggregator());

                var editions = repository.GetMonitoredEditionsForBookList(null);

                Assert.That(editions.Select(e => e.Id).OrderBy(id => id), Is.EqualTo(new[] { 1, 2 }));
            });
        }

        [Test]
        public void book_list_editions_should_not_load_chapters()
        {
            WithDatabase(database =>
            {
                var repository = new EditionRepository(database, new StubEventAggregator());

                var edition = repository.GetMonitoredEditionsForBookList(BookMediaType.Audiobook).Single();

                Assert.That(edition.Title, Is.EqualTo("Audiobook Edition"));
                Assert.That(edition.BookId, Is.EqualTo(1));
                Assert.That(edition.Monitored, Is.True);
                Assert.That(edition.Chapters, Is.Null.Or.Empty);
            });
        }

        [TestCase("bookList")]
        [TestCase("bookIds")]
        [TestCase("authors")]
        public void book_list_editions_should_be_guarded_as_display_projections(string queryKind)
        {
            WithDatabase(database =>
            {
                var repository = new EditionRepository(database, new StubEventAggregator());

                var edition = queryKind switch
                {
                    "bookList" => repository.GetMonitoredEditionsForBookList(BookMediaType.Audiobook).Single(),
                    "bookIds" => repository.GetMonitoredEditionsForBookIds(new[] { 1 }).Single(),
                    "authors" => repository.GetMonitoredEditionsForAuthors(new[] { 1 }, BookMediaType.Audiobook).Single(),
                    _ => throw new ArgumentOutOfRangeException(nameof(queryKind), queryKind, null)
                };

                Assert.That(edition, Is.TypeOf<DisplayEdition>());
                Assert.That(edition.LazyBook?.IsLoaded, Is.False);
                Assert.That(edition.Book.Id, Is.EqualTo(edition.BookId));
                var exception = Assert.Throws<InvalidOperationException>(() => repository.Update(edition));
                Assert.That(exception.Message, Does.Contain("Edition display projection"));
                var stored = repository.Get(edition.Id);
                Assert.That(stored, Is.TypeOf<Edition>());
                Assert.That(stored.Chapters.Select(c => c.Title), Is.EqualTo(new[] { "Chapter 1" }));
            });
        }

        [TestCase(BookMediaType.Audiobook, new[] { 1 })]
        [TestCase(BookMediaType.Ebook, new[] { 2 })]
        public void books_by_media_type_should_return_only_that_media_type(BookMediaType mediaType, int[] expectedBookIds)
        {
            WithDatabase(database =>
            {
                var repository = new BookRepository(database, new StubEventAggregator());

                var books = repository.GetBooksByMediaType(mediaType);

                Assert.That(books.Select(b => b.Id), Is.EqualTo(expectedBookIds));
            });
        }

        [TestCase(null, new[] { 4, 2, 5, 1, 6 })]
        [TestCase(BookMediaType.Ebook, new[] { 4, 2, 5, 1 })]
        public void postgres_display_rows_preserve_books_scan_order(BookMediaType? mediaType, int[] expectedIds)
        {
            var connectionString = Environment.GetEnvironmentVariable("CHAPTARRNG_POSTGRES_TEST_CONNECTION");
            if (string.IsNullOrWhiteSpace(connectionString))
            {
                Assert.Ignore("Set CHAPTARRNG_POSTGRES_TEST_CONNECTION to exercise PostgreSQL book list ordering.");
            }

            var schema = "book_list_" + Guid.NewGuid().ToString("N");
            var scoped = new NpgsqlConnectionStringBuilder(connectionString) { Pooling = false, SearchPath = schema };
            using var admin = new NpgsqlConnection(connectionString);
            admin.Open();
            admin.Execute($"CREATE SCHEMA {schema}");
            NpgsqlConnection Open()
            {
                var connection = new NpgsqlConnection(scoped.ConnectionString);
                connection.Open();
                // Force a heap scan of Books, and a merge join if SQL joins Authors.
                connection.Execute("""
                    SET enable_indexscan = off; SET enable_indexonlyscan = off; SET enable_bitmapscan = off;
                    SET enable_hashjoin = off; SET enable_nestloop = off;
                    """);
                return connection;
            }

            try
            {
                using var connection = Open();
                connection.Execute("""
                    CREATE TABLE "Authors" ("Id" INTEGER PRIMARY KEY);
                    CREATE TABLE "Books" ("Id" INTEGER PRIMARY KEY, "AuthorId" INTEGER, "MediaType" INTEGER,
                        "AudiobookMonitored" BOOLEAN, "EbookMonitored" BOOLEAN);
                    INSERT INTO "Authors" VALUES (1), (2);
                    INSERT INTO "Books" VALUES (4, 2, 1, false, true), (2, 1, 1, false, true),
                        (5, 2, 1, false, true), (1, 1, 1, false, true), (3, 999, 1, false, true), (6, 1, 0, true, false);
                    """);

                var database = new MainDatabase(new Database("main", Open));
                var repository = new BookRepository(database, new StubEventAggregator());

                Assert.That(repository.GetDisplayListRows(null, mediaType, false).Select(row => row.Id), Is.EqualTo(expectedIds));
            }
            finally
            {
                admin.Execute($"DROP SCHEMA {schema} CASCADE");
            }
        }

        private static void WithDatabase(Action<MainDatabase> action)
        {
            var databasePath = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"book_list_queries_{Guid.NewGuid():N}.db");
            var connectionString = new SqliteConnectionStringBuilder
            {
                DataSource = databasePath,
                Mode = SqliteOpenMode.ReadWriteCreate
            }.ToString();

            try
            {
                using (var connection = new SqliteConnection(connectionString))
                {
                    connection.Open();
                    CreateSchema<Author>(connection);
                    CreateSchema<Book>(connection);
                    CreateSchema<Edition>(connection);

                    connection.Execute("INSERT INTO \"Authors\" (\"Id\") VALUES (1);");
                    connection.Execute("INSERT INTO \"Books\" (\"Id\", \"AuthorId\", \"Title\", \"MediaType\") VALUES " +
                                       "(1, 1, 'Foundation', 0), " +
                                       "(2, 1, 'Foundation', 1);");
                    connection.Execute("INSERT INTO \"Editions\" (\"Id\", \"BookId\", \"Title\", \"Monitored\", \"Chapters\") VALUES " +
                                       "(1, 1, 'Audiobook Edition', 1, '[{\"title\":\"Chapter 1\"}]'), " +
                                       "(2, 2, 'Ebook Edition', 1, '[{\"title\":\"Chapter 1\"}]'), " +
                                       "(3, 2, 'Unmonitored Ebook Edition', 0, NULL);");
                }

                var database = new Database("main", () =>
                {
                    var conn = new SqliteConnection(connectionString);
                    conn.Open();
                    return conn;
                });

                action(new MainDatabase(database));
            }
            finally
            {
                try
                {
                    if (File.Exists(databasePath))
                    {
                        File.Delete(databasePath);
                    }
                }
                catch
                {
                }
            }
        }

        private static void CreateSchema<T>(SqliteConnection connection)
            where T : ModelBase
        {
            var excluded = TableMapping.Mapper.ExcludeProperties(typeof(T))
                .Select(property => property.Name)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);

            var tableName = TableMapping.Mapper.TableNameMapping(typeof(T));
            var columns = typeof(T)
                .GetProperties()
                .Where(property => property.Name == nameof(ModelBase.Id) || (property.IsMappableProperty() && !excluded.Contains(property.Name)))
                .GroupBy(property => property.Name, StringComparer.OrdinalIgnoreCase)
                .Select(group => group.First())
                .Select(property => property.Name == nameof(ModelBase.Id)
                    ? "\"Id\" INTEGER PRIMARY KEY AUTOINCREMENT"
                    : $"\"{property.Name}\" {GetSqliteColumnType(property)} NULL")
                .ToList();

            connection.Execute($"CREATE TABLE \"{tableName}\" ({string.Join(", ", columns)});");
        }

        private static string GetSqliteColumnType(System.Reflection.PropertyInfo property)
        {
            var type = Nullable.GetUnderlyingType(property.PropertyType) ?? property.PropertyType;

            if (type.IsEnum || type == typeof(int) || type == typeof(long) || type == typeof(bool))
            {
                return "INTEGER";
            }

            return "TEXT";
        }
    }
}
