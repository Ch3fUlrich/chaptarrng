using System.IO;
using Dapper;
using Microsoft.Data.Sqlite;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class EditionFtsDeletionMigrationFixture
    {
        [Test]
        public void upgrade_removes_stale_entries_and_edition_deletion_works_without_its_parents()
        {
            var directory = Directory.CreateTempSubdirectory("chaptarr-edition-fts-");
            try
            {
                var connectionString = new SqliteConnectionStringBuilder
                {
                    DataSource = Path.Combine(directory.FullName, "chaptarr.db"),
                    Pooling = false
                }.ToString();
                var migrations = new MigrationController(LogManager.GetCurrentClassLogger(), null);
                migrations.Migrate(connectionString, new MigrationContext(MigrationType.Main, 126), DatabaseType.SQLite);

                using (var old = new SqliteConnection(connectionString))
                {
                    old.Open();
                    old.Execute("""
                        INSERT INTO Authors (Id, Name, CleanName, Path, Added, Monitored) VALUES
                        (1, 'Original Author', 'originalauthor', '/library/original', '2020-01-01', 1),
                        (2, 'New Author', 'newauthor', '/library/new', '2020-01-01', 1);
                        INSERT INTO Books (Id, AuthorId, Title, CleanTitle, AnyEditionOk, Added, MediaType)
                        VALUES (10, 1, 'Fixture Book', 'fixturebook', 1, '2020-01-01', 0);
                        INSERT INTO Editions (Id, BookId, Title, MatchingTitle, NarratorNames, Monitored)
                        VALUES (100, 10, 'Fixture Edition', 'fixture edition', '["First Narrator","Second Narrator"]', 1);
                        INSERT INTO edition_fts (rowid, MatchingTitle) VALUES (999, 'orphan');
                        """);
                }

                migrations.Migrate(connectionString, new MigrationContext(MigrationType.Main, 127), DatabaseType.SQLite);
                using var db = new SqliteConnection(connectionString);
                db.Open();

                Assert.That(Match(db, "orphan"), Is.Zero);
                Assert.That(Match(db, "MatchingTitle:fixture AuthorName:original Narrator:second"), Is.EqualTo(1));
                Assert.That(db.ExecuteScalar<int>("SELECT count(*) FROM Books WHERE Id = 10 AND AuthorId = 1"), Is.EqualTo(1));

                var authorTrigger = db.ExecuteScalar<string>("SELECT sql FROM sqlite_master WHERE name = 'edition_fts_author_au'");
                Assert.That(authorTrigger, Does.Contain("WHEN old.Name IS NOT new.Name"));
                var bookTrigger = db.ExecuteScalar<string>("SELECT sql FROM sqlite_master WHERE name = 'edition_fts_book_au'");
                Assert.That(bookTrigger, Does.Contain("WHEN old.SeriesName IS NOT new.SeriesName OR old.AuthorId IS NOT new.AuthorId"));

                db.Execute("UPDATE Books SET AuthorId = 2 WHERE Id = 10");
                Assert.That(Match(db, "AuthorName:original"), Is.Zero);
                Assert.That(Match(db, "AuthorName:new"), Is.EqualTo(1));

                db.Execute("PRAGMA foreign_keys = OFF; DELETE FROM Books WHERE Id = 10; DELETE FROM Editions WHERE Id = 100;");
                Assert.That(Match(db, "fixture"), Is.Zero);
            }
            finally
            {
                directory.Delete(recursive: true);
            }
        }

        private static int Match(SqliteConnection db, string query) =>
            db.ExecuteScalar<int>("SELECT count(*) FROM edition_fts WHERE edition_fts MATCH @query", new { query });
    }
}
