using FluentMigrator;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace NzbDrone.Core.Datastore.Migration
{
    // Databases coming from the pre-NG fork recorded its own 108/109 in VersionInfo, so FluentMigrator treats NG's
    // 109_add_query_performance_indexes as already applied and skips it. Re-applying its (idempotent) index set here
    // repairs those databases and is a no-op on a clean NG database.
    [Migration(129)]
    public class add_grab_budget_log : NzbDroneMigrationBase
    {
        protected override void MainDbUpgrade()
        {
            Execute.WithConnection(HomelabMigrationHistory.EnsureQueryPerformanceIndexes);

            if (!Schema.Table("GrabBudgetLog").Exists())
            {
                Create.Table("GrabBudgetLog")
                    .WithColumn("Id").AsInt32().PrimaryKey().Identity()
                    .WithColumn("GrabbedAt").AsDateTime().NotNullable();
            }

            if (!Schema.Table("GrabBudgetLog").Index("IX_GrabBudgetLog_GrabbedAt").Exists())
            {
                Create.Index("IX_GrabBudgetLog_GrabbedAt")
                    .OnTable("GrabBudgetLog")
                    .OnColumn("GrabbedAt").Ascending();
            }
        }
    }
}
