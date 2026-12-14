using FluentMigrator;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace NzbDrone.Core.Datastore.Migration
{
    [Migration(128)]
    public class postgres_timestamps : NzbDroneMigrationBase
    {
        protected override void MainDbUpgrade() => ConvertTimestamps("""
            'ABSLookupHistory', 'ABSRateLimit', 'ApplicationStatus', 'AuthorSyncMetadata',
            'AuthorSyncQueue', 'Authors', 'Blacklist', 'Blocklist', 'BookFiles', 'Books',
            'Commands', 'ConversionJobs', 'DownloadClientFileSnapshots', 'DownloadClientStatus',
            'DownloadHistory', 'Editions', 'ExtraFiles', 'HardcoverLibraryImportListState',
            'History', 'ImportListBookIdentityCache', 'ImportListStatus', 'IndexerStatus',
            'MamUnsatisfiedSlotReservations', 'MetadataFiles', 'NarratorMetadata', 'Narrators',
            'NotificationStatus', 'OtherFiles', 'PendingAuthorImport', 'PendingImport',
            'PendingReleases', 'ProviderAliasIndex', 'ScheduledTasks', 'Series', 'UpdateHistory',
            'VersionInfo'
            """);

        protected override void LogDbUpgrade() => ConvertTimestamps("'Logs', 'VersionInfo'");

        protected override void CacheDbUpgrade() => ConvertTimestamps("'HttpResponse', 'VersionInfo'");

        private void ConvertTimestamps(string tables)
        {
            // Interpret existing wall-clock values as UTC. The original session time zone
            // is unknown. UTC also lets PostgreSQL perform the binary-compatible type cast.
            IfPostgres().Execute.Sql($"""
                SET LOCAL TIME ZONE 'UTC';
                DO $timestamps$
                DECLARE table_changes record;
                BEGIN
                    FOR table_changes IN
                        SELECT c.table_schema, c.table_name,
                               string_agg(format('ALTER COLUMN %I TYPE timestamptz', c.column_name),
                                          ', ' ORDER BY c.ordinal_position) AS alterations
                        FROM information_schema.columns c
                        JOIN information_schema.tables t
                          ON t.table_schema = c.table_schema AND t.table_name = c.table_name
                        WHERE c.table_schema = current_schema()
                          AND t.table_type = 'BASE TABLE'
                          AND c.table_name IN ({tables})
                          AND c.data_type = 'timestamp without time zone'
                        GROUP BY c.table_schema, c.table_name
                        ORDER BY c.table_name
                    LOOP
                        EXECUTE format('ALTER TABLE %I.%I %s', table_changes.table_schema,
                                       table_changes.table_name, table_changes.alterations);
                    END LOOP;
                END
                $timestamps$;
                """);
        }
    }
}
