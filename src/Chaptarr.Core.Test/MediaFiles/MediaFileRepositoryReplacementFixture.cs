using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Dapper;
using Microsoft.Data.Sqlite;
using NUnit.Framework;
using NzbDrone.Common.Messaging;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Events;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class MediaFileRepositoryReplacementFixture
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

        [Test]
        public void replace_many_should_delete_old_rows_and_insert_new_rows_in_one_transaction()
        {
            WithRepository((repository, connectionString) =>
            {
                InsertPath(connectionString, 1, "/library/old.epub");
                var replacement = NewFile("/library/new.epub");

                repository.ReplaceMany(
                    new List<BookFile> { replacement },
                    new List<BookFile> { new() { Id = 1, Path = "/library/old.epub" } });

                Assert.That(replacement.Id, Is.GreaterThan(0));
                Assert.That(ReadPaths(connectionString), Is.EqualTo(new[] { "/library/new.epub" }));
            });
        }

        [Test]
        public void replace_many_should_restore_deleted_rows_and_reset_generated_ids_when_insert_fails()
        {
            WithRepository((repository, connectionString) =>
            {
                InsertPath(connectionString, 1, "/library/old.epub");
                InsertPath(connectionString, 2, "/library/conflict.epub");
                var replacement = NewFile("/library/conflict.epub");

                Assert.Throws<SqliteException>(() => repository.ReplaceMany(
                    new List<BookFile> { replacement },
                    new List<BookFile> { new() { Id = 1, Path = "/library/old.epub" } }));

                Assert.That(replacement.Id, Is.Zero);
                Assert.That(ReadPaths(connectionString), Is.EqualTo(new[]
                {
                    "/library/old.epub",
                    "/library/conflict.epub"
                }));
            });
        }

        [TestCase(false)]
        [TestCase(true)]
        public void upgrade_receipt_has_the_same_transaction_outcome_as_book_files(bool fail)
        {
            WithRepository((repository, connectionString) =>
            {
                var id = Guid.NewGuid();
                using var connection = new SqliteConnection(connectionString);
                connection.Execute("""CREATE TABLE "Config" ("Id" INTEGER PRIMARY KEY, "Key" TEXT UNIQUE, "Value" TEXT);""");
                InsertPath(connectionString, 1, "/library/old.epub");
                InsertPath(connectionString, 2, "/library/occupied.epub");
                var replacement = NewFile(fail ? "/library/occupied.epub" : "/library/new.epub");
                var deleted = new List<BookFile> { new() { Id = 1, Path = "/library/old.epub" } };

                if (fail)
                {
                    Assert.Throws<SqliteException>(() => repository.ReplaceMany(new() { replacement }, deleted, id));
                }
                else
                {
                    repository.ReplaceMany(new() { replacement }, deleted, id);
                }

                Assert.That(repository.HasUpgradeCommit(id), Is.EqualTo(!fail));
                Assert.That(ReadPaths(connectionString), Does.Contain(fail ? "/library/old.epub" : "/library/new.epub"));
                repository.ClearUpgradeCommit(id);
                Assert.That(repository.HasUpgradeCommit(id), Is.False);
            });
        }

        [Test]
        public void match_attempt_updates_preserve_a_concurrently_linked_edition()
        {
            WithRepository((repository, connectionString) =>
            {
                var searchedAt = new DateTime(2026, 1, 4, 5, 6, 7, DateTimeKind.Utc);
                var file = repository.Insert(NewFile("/library/unmapped.epub"));
                using var connection = new SqliteConnection(connectionString);
                connection.Execute("UPDATE \"BookFiles\" SET \"EditionId\" = 42 WHERE \"Id\" = @Id;", new { file.Id });

                file.LastMatchAttempt = searchedAt;
                file.LastRemoteSearchTime = searchedAt;
                file.MatchDetails = "NO_MATCH";
                new MediaFileService(repository, null, null, null).UpdateMatchAttempts(new List<BookFile> { file });

                var persisted = connection.QuerySingle<BookFile>("""
                    SELECT "EditionId", "LastMatchAttempt", "LastRemoteSearchTime", "MatchDetails"
                    FROM "BookFiles" WHERE "Id" = @Id;
                    """, new { file.Id });
                Assert.That(persisted.EditionId, Is.EqualTo(42));
                Assert.That(persisted.LastMatchAttempt, Is.EqualTo(searchedAt));
                Assert.That(persisted.LastRemoteSearchTime, Is.EqualTo(searchedAt));
                Assert.That(persisted.MatchDetails, Is.EqualTo("NO_MATCH"));
            });
        }

        [Test]
        public void insert_many_ignore_duplicate_paths_should_persist_remote_search_time()
        {
            WithRepository((repository, connectionString) =>
            {
                var searchedAt = new DateTime(2026, 1, 4, 5, 6, 7, DateTimeKind.Utc);
                var file = NewFile("/library/unmapped.epub");
                file.Size = 123;
                file.LastRemoteSearchTime = searchedAt;

                Assert.That(repository.InsertManyIgnoreDuplicatePaths(new List<BookFile> { file }), Is.EqualTo(1));

                using var connection = new SqliteConnection(connectionString);
                connection.Open();
                var persisted = connection.ExecuteScalar<DateTime?>(
                    "SELECT \"LastRemoteSearchTime\" FROM \"BookFiles\" WHERE \"Path\" = @path;",
                    new { path = file.Path });
                Assert.That(persisted, Is.EqualTo(searchedAt));
            });
        }

        [TestCase(null)]
        [TestCase("ebook")]
        public void scan_file_stats_should_preserve_remote_search_marker(string mediaType)
        {
            WithRepository((repository, _) =>
            {
                var searchedAt = new DateTime(2026, 1, 4, 5, 6, 7, DateTimeKind.Utc);
                var libraryPath = Path.Combine(TestContext.CurrentContext.WorkDirectory, "scan-library");
                var file = NewFile(Path.Combine(libraryPath, "author", "previously-searched.epub"));
                file.Size = 123;
                file.EditionId = 0;
                file.LastRemoteSearchTime = searchedAt;

                Assert.That(repository.InsertManyIgnoreDuplicatePaths(new List<BookFile> { file }), Is.EqualTo(1));

                var scanned = repository.GetFileStatsWithBasePath(libraryPath, mediaType);

                Assert.That(scanned, Has.Count.EqualTo(1));
                Assert.That(scanned[0].LastRemoteSearchTime, Is.EqualTo(searchedAt),
                    "the scheduled matched-only rescan must not lose a persisted completed-search marker");
            });
        }

        private static BookFile NewFile(string path)
        {
            return new BookFile
            {
                Path = path,
                DateAdded = DateTime.UtcNow,
                Modified = DateTime.UtcNow,
                MediaType = "ebook",
                Part = 1
            };
        }

        private static void WithRepository(Action<MediaFileRepository, string> action)
        {
            var databasePath = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"bookfile_replace_{Guid.NewGuid():N}.db");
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
                    CreateBookFilesSchema(connection);
                    connection.Execute(@"CREATE UNIQUE INDEX ""IX_BookFiles_Path_Unique"" ON ""BookFiles"" (""Path"");");
                }

                var database = new Database("main", () =>
                {
                    var connection = new SqliteConnection(connectionString);
                    connection.Open();
                    return connection;
                });

                action(new MediaFileRepository(new MainDatabase(database), new StubEventAggregator()), connectionString);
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

        private static void CreateBookFilesSchema(SqliteConnection connection)
        {
            var excluded = TableMapping.Mapper.ExcludeProperties(typeof(BookFile))
                .Select(property => property.Name)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);

            var columns = typeof(BookFile)
                .GetProperties()
                .Where(property => property.Name == nameof(ModelBase.Id) ||
                                   property.IsMappableProperty() && !excluded.Contains(property.Name))
                .GroupBy(property => property.Name, StringComparer.OrdinalIgnoreCase)
                .Select(group => group.First())
                .Select(property => property.Name == nameof(ModelBase.Id)
                    ? "\"Id\" INTEGER PRIMARY KEY AUTOINCREMENT"
                    : $"\"{property.Name}\" {GetSqliteColumnType(property.PropertyType)} NULL")
                .ToList();

            connection.Execute($"CREATE TABLE \"BookFiles\" ({string.Join(", ", columns)});");
        }

        private static string GetSqliteColumnType(Type propertyType)
        {
            var type = Nullable.GetUnderlyingType(propertyType) ?? propertyType;
            return type.IsEnum || type == typeof(int) || type == typeof(long) || type == typeof(bool)
                ? "INTEGER"
                : "TEXT";
        }

        private static void InsertPath(string connectionString, int id, string path)
        {
            using var connection = new SqliteConnection(connectionString);
            connection.Open();
            connection.Execute("INSERT INTO \"BookFiles\" (\"Id\", \"Path\") VALUES (@id, @path);", new { id, path });
        }

        private static List<string> ReadPaths(string connectionString)
        {
            using var connection = new SqliteConnection(connectionString);
            connection.Open();
            return connection.Query<string>("SELECT \"Path\" FROM \"BookFiles\" ORDER BY \"Id\";").ToList();
        }
    }
}
