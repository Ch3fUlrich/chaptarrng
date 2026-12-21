using FluentMigrator;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace NzbDrone.Core.Datastore.Migration
{
    [Migration(133)]
    public class homelab_postgres_timestamps : NzbDroneMigrationBase
    {
        protected override void MainDbUpgrade()
        {
            // Like 128, interpret stored wall-clock values as UTC and allow a
            // binary-compatible cast. These tables were added after 128 ran.
            IfPostgres().Execute.Sql("""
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
                          AND c.table_name IN ('GrabBudgetLog', 'GrabBudgetBatch', 'MissingSearchAttempt')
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
