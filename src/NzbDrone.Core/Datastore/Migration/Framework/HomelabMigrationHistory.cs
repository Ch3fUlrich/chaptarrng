using System.Collections.Generic;
using System.Data;
using System.Data.Common;
using Dapper;
using Microsoft.Data.Sqlite;
using NLog;
using Npgsql;

namespace NzbDrone.Core.Datastore.Migration.Framework
{
    internal static class HomelabMigrationHistory
    {
        private sealed record ForkMigration(int OldVersion, int NewVersion, string Description);

        private static readonly ForkMigration[] ForkMigrations =
        {
            new(121, 129, "add_grab_budget_log"),
            new(122, 130, "add_grab_budget_batch"),
            new(123, 131, "add_missing_search_attempt"),
            new(124, 132, "add_illustrated_ebook_qualities")
        };

        // Move only the fork's history before FluentMigrator reads it. Updating the
        // number in place retains the original timestamp and exact description.
        public static void Remap(string connectionString, DatabaseType databaseType, Logger logger)
        {
            using DbConnection connection = databaseType == DatabaseType.SQLite
                ? new SqliteConnection(connectionString)
                : new NpgsqlConnection(connectionString);
            connection.Open();
            using var transaction = connection.BeginTransaction();
            var hasDescriptionQuery = databaseType == DatabaseType.SQLite
                ? "SELECT COUNT(*) FROM pragma_table_info('VersionInfo') WHERE name = 'Description'"
                : """
                  SELECT COUNT(*) FROM information_schema.columns
                  WHERE table_schema = current_schema() AND table_name = 'VersionInfo' AND column_name = 'Description'
                  """;
            if (connection.ExecuteScalar<long>(hasDescriptionQuery, transaction: transaction) == 0)
            {
                return;
            }

            if (databaseType == DatabaseType.PostgreSQL)
            {
                connection.Execute("""LOCK TABLE "VersionInfo" IN SHARE ROW EXCLUSIVE MODE""", transaction: transaction);
            }

            var moved = new List<ForkMigration>();
            var removed = new List<ForkMigration>();
            foreach (var migration in ForkMigrations)
            {
                const string oldRow = """
                    SELECT COUNT(*) FROM "VersionInfo" WHERE "Version" = @OldVersion AND "Description" = @Description
                    """;
                if (connection.ExecuteScalar<long>(oldRow, migration, transaction) == 0)
                {
                    continue;
                }

                const string newRow = """SELECT COUNT(*) FROM "VersionInfo" WHERE "Version" = @NewVersion""";
                if (connection.ExecuteScalar<long>(newRow, migration, transaction) > 0)
                {
                    connection.Execute("""
                        DELETE FROM "VersionInfo" WHERE "Version" = @OldVersion AND "Description" = @Description
                        """, migration, transaction);
                    removed.Add(migration);
                }
                else
                {
                    connection.Execute("""
                        UPDATE "VersionInfo" SET "Version" = @NewVersion
                        WHERE "Version" = @OldVersion AND "Description" = @Description
                        """, migration, transaction);
                    moved.Add(migration);
                }

                if (migration.NewVersion == 129)
                {
                    // The remapped history makes FluentMigrator skip 129. Perform
                    // its index repair here too for databases that skipped NG's 109.
                    EnsureQueryPerformanceIndexes(connection, transaction);
                }
            }

            transaction.Commit();
            foreach (var migration in moved)
            {
                logger.Info("Moved fork migration {0} ({1}) to {2}", migration.OldVersion, migration.Description, migration.NewVersion);
            }

            foreach (var migration in removed)
            {
                logger.Info("Removed duplicate fork migration {0} ({1}) because version {2} already exists", migration.OldVersion, migration.Description, migration.NewVersion);
            }
        }

        // Mirrors upstream migration 109 for databases that recorded a different
        // migration at that number. Keep the title expression aligned with BookRepository.
        public static void EnsureQueryPerformanceIndexes(IDbConnection connection, IDbTransaction transaction)
        {
            // PostgreSQL resolves unqualified DROP through the whole search path.
            // Keep the repair in the same schema FluentMigrator migrates.
            var schema = string.Empty;
            if (connection is NpgsqlConnection)
            {
                var currentSchema = connection.ExecuteScalar<string>("SELECT current_schema()", transaction: transaction);
                using var identifier = new NpgsqlCommandBuilder();
                schema = identifier.QuoteIdentifier(currentSchema) + ".";
            }

            var tablesQuery = connection is NpgsqlConnection
                ? """
                  SELECT table_name FROM information_schema.tables
                  WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'
                  """
                : "SELECT name FROM sqlite_master WHERE type = 'table'";
            var tables = new HashSet<string>(connection.Query<string>(tablesQuery, transaction: transaction));

            if (tables.Contains("BookFiles"))
            {
                connection.Execute($"""
                    CREATE INDEX IF NOT EXISTS "IX_BookFiles_EditionId_Size" ON {schema}"BookFiles" ("EditionId", "Size");
                    DROP INDEX IF EXISTS {schema}"IX_BookFiles_EditionId";
                    """, transaction: transaction);
            }

            if (tables.Contains("Books"))
            {
                connection.Execute($"""
                    CREATE INDEX IF NOT EXISTS "IX_Books_AuthorId_ReleaseDate_Id" ON {schema}"Books" ("AuthorId", "ReleaseDate", "Id");
                    CREATE INDEX IF NOT EXISTS "IX_Books_MediaType_TitleSort"
                        ON {schema}"Books" ("MediaType", (LOWER(COALESCE("CleanTitle", "Title", ''))), "Id", "CleanTitle", "Title");
                    """, transaction: transaction);
            }

            if (tables.Contains("Editions"))
            {
                connection.Execute($"""
                    CREATE INDEX IF NOT EXISTS "IX_Editions_Monitored_BookId" ON {schema}"Editions" ("Monitored", "BookId");
                    DROP INDEX IF EXISTS {schema}"IX_Editions_Monitored";
                    """, transaction: transaction);
            }
        }
    }
}
