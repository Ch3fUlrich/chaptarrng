using FluentMigrator;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace NzbDrone.Core.Datastore.Migration
{
    [Migration(135)]
    public class add_grab_reservation_start : NzbDroneMigrationBase
    {
        protected override void MainDbUpgrade()
        {
            if (!Schema.Table("GrabBudgetLog").Column("ReservationStartedAt").Exists())
            {
                IfDatabase("sqlite").Alter.Table("GrabBudgetLog").AddColumn("ReservationStartedAt").AsDateTime().Nullable();
                IfPostgres().Alter.Table("GrabBudgetLog").AddColumn("ReservationStartedAt").AsCustom("timestamptz").Nullable();
            }
        }
    }
}
