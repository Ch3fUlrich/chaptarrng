using System;
using System.IO;
using System.Linq;
using Dapper;
using Microsoft.Data.Sqlite;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class HomelabMigrationHistoryFixture
    {
        private const string AppliedOn = "2026-10-25 01:02:03";

        private string _path;
        private string _connectionString;
        private MigrationController _controller;

        [SetUp]
        public void SetUp()
        {
            _path = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"fork_history_{Guid.NewGuid():N}.db");
            _connectionString = new SqliteConnectionStringBuilder { DataSource = _path, Pooling = false }.ToString();
            _controller = new MigrationController(LogManager.GetLogger(nameof(HomelabMigrationHistoryFixture)), null);
        }

        [TearDown]
        public void TearDown()
        {
            File.Delete(_path);
        }

        [TestCase(true, false)]
        [TestCase(false, true)]
        public void should_upgrade_colliding_fork_history_and_keep_data(bool hasIllustratedQualities, bool batchAlreadyRemapped)
        {
            MigrateTo(120);
            using var db = new SqliteConnection(_connectionString);
            db.Open();
            db.Execute("""
                CREATE TABLE "GrabBudgetLog" ("Id" INTEGER PRIMARY KEY, "GrabbedAt" DATETIME NOT NULL);
                CREATE INDEX "IX_GrabBudgetLog_GrabbedAt" ON "GrabBudgetLog" ("GrabbedAt");
                INSERT INTO "GrabBudgetLog" VALUES (1, @AppliedOn);
                CREATE TABLE "GrabBudgetBatch" ("Id" INTEGER PRIMARY KEY, "StartedAt" DATETIME NOT NULL,
                    "Grabbed" INTEGER NOT NULL, "Skipped" INTEGER NOT NULL, "Failed" INTEGER NOT NULL,
                    "StopReason" INTEGER NOT NULL, "Details" TEXT);
                CREATE INDEX "IX_GrabBudgetBatch_StartedAt" ON "GrabBudgetBatch" ("StartedAt");
                INSERT INTO "GrabBudgetBatch" VALUES (1, @AppliedOn, 1, 2, 3, 0, 'retained batch');
                CREATE TABLE "MissingSearchAttempt" ("Id" INTEGER PRIMARY KEY, "BookId" INTEGER NOT NULL,
                    "Attempts" INTEGER NOT NULL, "LastAttemptAt" DATETIME NOT NULL);
                CREATE UNIQUE INDEX "IX_MissingSearchAttempt_BookId" ON "MissingSearchAttempt" ("BookId");
                INSERT INTO "MissingSearchAttempt" VALUES (1, 42, 3, @AppliedOn);
                INSERT INTO "VersionInfo" ("Version", "AppliedOn", "Description") VALUES
                    (121, @AppliedOn, 'add_grab_budget_log'),
                    (122, @AppliedOn, 'add_grab_budget_batch'),
                    (123, @AppliedOn, 'add_missing_search_attempt');
                UPDATE "VersionInfo" SET "Description" = 'add_grab_budget_batch' WHERE "Version" = 109;
                DROP INDEX "IX_BookFiles_EditionId_Size";
                DROP INDEX "IX_Books_AuthorId_ReleaseDate_Id";
                DROP INDEX "IX_Books_MediaType_TitleSort";
                DROP INDEX "IX_Editions_Monitored_BookId";
                """, new { AppliedOn });

            if (hasIllustratedQualities)
            {
                db.Execute("""
                    INSERT INTO "VersionInfo" ("Version", "AppliedOn", "Description")
                    VALUES (124, @AppliedOn, 'add_illustrated_ebook_qualities');
                    INSERT INTO "QualityDefinitions" ("Quality", "Title", "MinSize")
                    VALUES (5, 'CBZ', 0), (6, 'CBR', 0), (7, 'CB7', 0);
                    """, new { AppliedOn });
            }

            var targetBatchAppliedOn = batchAlreadyRemapped ? "2026-11-01 01:02:03" : AppliedOn;
            if (batchAlreadyRemapped)
            {
                db.Execute("""
                    INSERT INTO "VersionInfo" ("Version", "AppliedOn", "Description")
                    VALUES (130, @targetBatchAppliedOn, 'retained target history');
                    """, new { targetBatchAppliedOn });
            }

            MigrateTo();
            Assert.Multiple(() =>
            {
                Assert.That(ReadHistory(db).Where(r => r.Version is >= 121 and <= 128).Select(r => r.Version),
                    Is.EqualTo(Enumerable.Range(121, 8)));
                AssertHistory(db, 129, "add_grab_budget_log", AppliedOn);
                AssertHistory(db, 130, batchAlreadyRemapped ? "retained target history" : "add_grab_budget_batch", targetBatchAppliedOn);
                AssertHistory(db, 131, "add_missing_search_attempt", AppliedOn);
                Assert.That(ReadHistory(db).Single(r => r.Version == 132).Description, Is.EqualTo("add_illustrated_ebook_qualities"));
                if (hasIllustratedQualities)
                {
                    AssertHistory(db, 132, "add_illustrated_ebook_qualities", AppliedOn);
                }

                Assert.That(db.Query<string>("SELECT Title FROM QualityDefinitions WHERE Quality BETWEEN 5 AND 7 ORDER BY Quality"),
                    Is.EqualTo(new[] { "CBZ", "CBR", "CB7" }));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM pragma_table_info('Books') WHERE name = 'AdditionalMetadataProviderId'"), Is.EqualTo(1));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM pragma_table_info('BookFiles') WHERE name = 'LastRemoteSearchTime'"), Is.EqualTo(1));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM pragma_table_info('PendingAuthorImport') WHERE name = 'SelectedRemoteEditions'"), Is.EqualTo(1));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM pragma_table_info('Authors') WHERE name LIKE 'BookshelfNG%QualityProfileId'"), Is.EqualTo(3));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM sqlite_master WHERE tbl_name = 'BookshelfLegacyIdentityMap' AND name LIKE 'IX_%CaseLookup'"), Is.EqualTo(2));
                Assert.That(db.QuerySingle<string>("SELECT sql FROM sqlite_master WHERE name = 'edition_fts'"), Does.Contain("contentless_delete=1"));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('IX_BookFiles_EditionId_Size', 'IX_Books_AuthorId_ReleaseDate_Id', 'IX_Books_MediaType_TitleSort', 'IX_Editions_Monitored_BookId')"), Is.EqualTo(4));

                Assert.That(db.QuerySingle<string>("SELECT GrabbedAt FROM GrabBudgetLog WHERE Id = 1"), Is.EqualTo(AppliedOn));
                Assert.That(db.QuerySingle<string>("SELECT Details FROM GrabBudgetBatch WHERE Id = 1"), Is.EqualTo("retained batch"));
                Assert.That(db.QuerySingle<int>("SELECT Attempts FROM MissingSearchAttempt WHERE BookId = 42"), Is.EqualTo(3));
            });

            var history = ReadHistory(db);
            var schemaVersion = db.QuerySingle<int>("PRAGMA schema_version");
            MigrateTo();
            Assert.That(ReadHistory(db), Is.EqualTo(history));
            Assert.That(db.QuerySingle<int>("PRAGMA schema_version"), Is.EqualTo(schemaVersion));
            Assert.That(db.QuerySingle<string>("PRAGMA integrity_check"), Is.EqualTo("ok"));
        }

        [Test]
        public void should_leave_matching_version_numbers_from_upstream_untouched()
        {
            MigrateTo(128);
            using var db = new SqliteConnection(_connectionString);
            var upstreamHistory = ReadHistory(db);

            MigrateTo();

            Assert.That(ReadHistory(db).Where(r => r.Version <= 128), Is.EqualTo(upstreamHistory));
            Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN ('GrabBudgetLog', 'GrabBudgetBatch')"), Is.EqualTo(2));
        }

        [Test]
        public void should_create_and_reapply_migration_131_on_an_upstream_database()
        {
            MigrateTo(128);
            using var db = new SqliteConnection(_connectionString);
            var upstreamHistory = ReadHistory(db);

            MigrateTo();
            Assert.That(ReadHistory(db).Where(r => r.Version <= 128), Is.EqualTo(upstreamHistory));
            Assert.That(ReadHistory(db).Single(r => r.Version == 131).Description, Is.EqualTo("add_missing_search_attempt"));
            Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM pragma_index_list('MissingSearchAttempt') WHERE name = 'IX_MissingSearchAttempt_BookId' AND [unique] = 1"), Is.EqualTo(1));
            db.Execute("INSERT INTO MissingSearchAttempt (BookId, Attempts, LastAttemptAt) VALUES (42, 3, @AppliedOn)", new { AppliedOn });
            db.Execute("DELETE FROM VersionInfo WHERE Version = 131");

            MigrateTo();
            Assert.That(db.QuerySingle<int>("SELECT Attempts FROM MissingSearchAttempt WHERE BookId = 42"), Is.EqualTo(3));
            Assert.That(ReadHistory(db).Single(r => r.Version == 131).Description, Is.EqualTo("add_missing_search_attempt"));
        }

        [Test]
        public void should_apply_and_reapply_migration_133_without_changing_sqlite_schema()
        {
            MigrateTo(132);
            using var db = new SqliteConnection(_connectionString);
            db.Execute("INSERT INTO GrabBudgetLog (GrabbedAt) VALUES (@AppliedOn)", new { AppliedOn });
            var schemaVersion = db.QuerySingle<int>("PRAGMA schema_version");

            MigrateTo(133);
            Assert.That(ReadHistory(db).SingleOrDefault(r => r.Version == 133).Description, Is.EqualTo("homelab_postgres_timestamps"));
            db.Execute("DELETE FROM VersionInfo WHERE Version = 133");

            MigrateTo(133);
            Assert.That(ReadHistory(db).Single(r => r.Version == 133).Description, Is.EqualTo("homelab_postgres_timestamps"));
            Assert.That(db.QuerySingle<int>("PRAGMA schema_version"), Is.EqualTo(schemaVersion));
            Assert.That(db.QuerySingle<string>("SELECT GrabbedAt FROM GrabBudgetLog"), Is.EqualTo(AppliedOn));
        }

        [Test]
        public void should_log_duplicate_history_removal_even_when_index_tables_are_absent()
        {
            using var db = new SqliteConnection(_connectionString);
            db.Execute("""
                CREATE TABLE "VersionInfo" ("Version" INTEGER NOT NULL, "Description" TEXT NOT NULL);
                INSERT INTO "VersionInfo" VALUES (121, 'add_grab_budget_log'), (129, 'add_grab_budget_log');
                """);

            using var logFactory = new LogFactory();
            var target = new NLog.Targets.MemoryTarget { Layout = "${level} ${message}" };
            var config = new NLog.Config.LoggingConfiguration();
            config.AddRule(LogLevel.Info, LogLevel.Info, target);
            logFactory.Configuration = config;

            HomelabMigrationHistory.Remap(_connectionString, DatabaseType.SQLite, logFactory.GetCurrentClassLogger());

            Assert.That(db.Query<int>("SELECT Version FROM VersionInfo"), Is.EqualTo(new[] { 129 }));
            Assert.That(target.Logs, Has.Exactly(1).Matches<string>(message =>
                message.StartsWith("Info Removed duplicate fork migration 121 (add_grab_budget_log)", StringComparison.Ordinal) && message.Contains("129")));
        }

        private void MigrateTo(long? version = null)
        {
            _controller.Migrate(_connectionString, new MigrationContext(MigrationType.Main, version), DatabaseType.SQLite);
        }

        private static (int Version, string Description, string AppliedOn)[] ReadHistory(SqliteConnection db)
        {
            return db.Query<(int, string, string)>("SELECT Version, Description, AppliedOn FROM VersionInfo ORDER BY Version").ToArray();
        }

        private static void AssertHistory(SqliteConnection db, int version, string description, string appliedOn)
        {
            Assert.That(ReadHistory(db).Single(r => r.Version == version), Is.EqualTo((version, description, appliedOn)));
        }
    }
}
