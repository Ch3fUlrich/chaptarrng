using System;
using Dapper;
using NLog;
using Npgsql;
using NUnit.Framework;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class PostgresTimestampMigrationFixture
    {
        [TestCase(MigrationType.Main, 128, "Blocklist", "PublishedDate",
            """INSERT INTO "Blocklist" ("SourceTitle", "Quality", "Date", "PublishedDate", "AuthorProviderIds", "BookProviderIds") VALUES ('fixture', '{}', @stamp, @stamp, '[]', '[]')""")]
        [TestCase(MigrationType.Log, 128, "Logs", "Time",
            """INSERT INTO "Logs" ("Message", "Time", "Logger", "Level") VALUES ('fixture', @stamp, 'fixture', 'Info')""")]
        [TestCase(MigrationType.Cache, 128, "HttpResponse", "Expiry",
            """INSERT INTO "HttpResponse" ("Url", "LastRefresh", "Expiry", "Value", "StatusCode") VALUES ('fixture', @stamp, @stamp, '{}', 200)""")]
        [TestCase(MigrationType.Main, 133, "GrabBudgetLog", "GrabbedAt",
            """INSERT INTO "GrabBudgetLog" ("GrabbedAt") VALUES (@stamp)""")]
        [TestCase(MigrationType.Main, 133, "GrabBudgetBatch", "StartedAt",
            """INSERT INTO "GrabBudgetBatch" ("StartedAt", "Grabbed", "Skipped", "Failed", "StopReason") VALUES (@stamp, 1, 0, 0, 0)""")]
        [TestCase(MigrationType.Main, 133, "MissingSearchAttempt", "LastAttemptAt",
            """INSERT INTO "MissingSearchAttempt" ("LastAttemptAt", "BookId", "Attempts") VALUES (@stamp, @bookId, 1)""")]
        public void timestamps_preserve_saved_clock_values_and_store_new_utc_instants(
            MigrationType type, int migrationVersion, string table, string column, string insert)
        {
            var testConnection = Environment.GetEnvironmentVariable("CHAPTARRNG_POSTGRES_TEST_CONNECTION");
            if (string.IsNullOrWhiteSpace(testConnection))
            {
                Assert.Ignore("Set CHAPTARRNG_POSTGRES_TEST_CONNECTION to exercise PostgreSQL timestamp migrations.");
            }

            var schema = "upstream_timestamps_" + Guid.NewGuid().ToString("N");
            using var admin = new NpgsqlConnection(testConnection);
            admin.Open();
            admin.Execute($"""CREATE SCHEMA "{schema}";""");
            try
            {
                var builder = new NpgsqlConnectionStringBuilder(testConnection)
                {
                    SearchPath = schema,
                    Timezone = "America/New_York",
                    Pooling = false
                };
                var migrations = new MigrationController(LogManager.GetCurrentClassLogger(), null);
                migrations.Migrate(builder.ConnectionString, new MigrationContext(type, migrationVersion - 1), DatabaseType.PostgreSQL);
                using var connection = new NpgsqlConnection(builder.ConnectionString);
                connection.Open();
                var saved = new DateTime(2026, 11, 1, 5, 30, 0);
                connection.Execute(insert, new { stamp = saved, bookId = 42 });
                connection.Execute("""CREATE TABLE "Unrelated" ("When" timestamp without time zone);""");
                var before = connection.ExecuteScalar<DateTime>($"""SELECT "{column}" FROM "{table}" """);
                Assert.That(before, Is.EqualTo(saved));
                var oldHeap = connection.ExecuteScalar<uint>("SELECT pg_relation_filenode(to_regclass(@table))", new { table = $"\"{table}\"" });

                migrations.Migrate(builder.ConnectionString, new MigrationContext(type, migrationVersion), DatabaseType.PostgreSQL);

                Assert.That(connection.ExecuteScalar<uint>("SELECT pg_relation_filenode(to_regclass(@table))", new { table = $"\"{table}\"" }), Is.EqualTo(oldHeap));
                Assert.That(connection.ExecuteScalar<string>($"""SELECT pg_typeof("{column}")::text FROM "{table}" """),
                    Is.EqualTo("timestamp with time zone"));
                Assert.That(connection.ExecuteScalar<DateTime>($"""SELECT "{column}" FROM "{table}" """),
                    Is.EqualTo(DateTime.SpecifyKind(saved, DateTimeKind.Utc)));
                Assert.That(connection.ExecuteScalar<string>("""
                    SELECT data_type FROM information_schema.columns
                    WHERE table_schema = current_schema() AND table_name = 'Unrelated'
                    """), Is.EqualTo("timestamp without time zone"));

                var current = new DateTime(2026, 12, 12, 17, 12, 1, DateTimeKind.Utc);
                connection.Execute(insert.Replace("'fixture'", "'fixture-new'"), new { stamp = current, bookId = 43 });
                var reloaded = connection.ExecuteScalar<DateTime>($"""SELECT "{column}" FROM "{table}" ORDER BY "Id" DESC LIMIT 1""");
                Assert.That(reloaded, Is.EqualTo(current));
                Assert.That(reloaded.Kind, Is.EqualTo(DateTimeKind.Utc));
            }
            finally
            {
                admin.Execute($"""DROP SCHEMA "{schema}" CASCADE;""");
            }
        }
    }
}
