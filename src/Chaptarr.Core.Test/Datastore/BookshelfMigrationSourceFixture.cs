using NUnit.Framework;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class BookshelfMigrationSourceFixture
    {
        [TestCase(1, true)]
        [TestCase(157, true)]
        [TestCase(BookshelfNGCompatibilityProfile.LatestSupportedSourceSchemaVersion, false)]
        public void source_migrations_run_only_when_the_schema_is_older_than_the_supported_head(int version, bool expected)
        {
            Assert.That(MigrationController.RequiresBookshelfSourceUpgrade(version), Is.EqualTo(expected));
        }
    }
}
