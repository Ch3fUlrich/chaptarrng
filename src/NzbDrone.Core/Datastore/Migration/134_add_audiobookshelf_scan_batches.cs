using FluentMigrator;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace NzbDrone.Core.Datastore.Migration
{
    [Migration(134)]
    public class add_audiobookshelf_scan_batches : NzbDroneMigrationBase
    {
        protected override void MainDbUpgrade()
        {
            if (!Schema.Table("AudioBookShelfScanBatches").Exists())
            {
                Create.Table("AudioBookShelfScanBatches")
                    .WithColumn("DefinitionId").AsInt32().NotNullable().PrimaryKey()
                    .WithColumn("LibraryKey").AsString().NotNullable().PrimaryKey()
                    .WithColumn("LibraryId").AsString().NotNullable()
                    .WithColumn("Imports").AsInt32().NotNullable()
                    .WithColumn("Renames").AsInt32().NotNullable()
                    .WithColumn("Deletes").AsInt32().NotNullable()
                    .WithColumn("Samples").AsString(int.MaxValue).NotNullable();
            }
        }
    }
}
