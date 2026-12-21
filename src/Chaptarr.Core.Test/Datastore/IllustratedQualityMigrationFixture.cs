using System;
using System.IO;
using System.Text.Json.Nodes;
using Dapper;
using Microsoft.Data.Sqlite;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Migration.Framework;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class IllustratedQualityMigrationFixture
    {
        [TestCase(6, "Other", "Quality id 6")]
        [TestCase(7, "Other", "Quality id 7")]
        [TestCase(5, "Other", "Quality id 5")]
        [TestCase(42, "cbr", "Quality title CBR")]
        public void conflicting_reserved_quality_rolls_back(int quality, string title, string conflict)
        {
            var path = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"illustrated_conflict_{Guid.NewGuid():N}.db");
            var connectionString = new SqliteConnectionStringBuilder { DataSource = path, Pooling = false }.ToString();
            try
            {
                Migrate(connectionString, 131);
                using var db = new SqliteConnection(connectionString);
                db.Open();
                db.Execute("INSERT INTO QualityDefinitions (Quality, Title, MinSize, MaxSize) VALUES (@quality, @title, 12, 34)", new { quality, title });
                var ids = db.Query<int>("SELECT Quality FROM QualityDefinitions ORDER BY Quality").AsList();
                var profiles = db.Query<string>("SELECT Items FROM QualityProfiles ORDER BY Id").AsList();

                var error = Assert.Catch<Exception>(() => Migrate(connectionString, 132));

                Assert.That(error.ToString(), Does.Contain($"{conflict} conflicts"));
                Assert.That(db.Query<int>("SELECT Quality FROM QualityDefinitions ORDER BY Quality"), Is.EqualTo(ids));
                Assert.That(db.QuerySingle<string>("SELECT Title FROM QualityDefinitions WHERE Quality = @quality", new { quality }), Is.EqualTo(title));
                Assert.That(db.QuerySingle<double>("SELECT MinSize FROM QualityDefinitions WHERE Quality = @quality", new { quality }), Is.EqualTo(12));
                Assert.That(db.QuerySingle<double>("SELECT MaxSize FROM QualityDefinitions WHERE Quality = @quality", new { quality }), Is.EqualTo(34));
                Assert.That(db.Query<string>("SELECT Items FROM QualityProfiles ORDER BY Id"), Is.EqualTo(profiles));
                Assert.That(db.QuerySingle<int>("SELECT COUNT(*) FROM VersionInfo WHERE Version=132"), Is.Zero);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Test]
        public void preserves_preexisting_quality_rows_and_reapplies_idempotently()
        {
            var path = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"illustrated_reapply_{Guid.NewGuid():N}.db");
            var connectionString = new SqliteConnectionStringBuilder { DataSource = path, Pooling = false }.ToString();
            try
            {
                Migrate(connectionString, 131);
                using var db = new SqliteConnection(connectionString);
                db.Open();
                db.Execute("INSERT INTO QualityDefinitions (Quality, Title, MinSize, MaxSize, PreferredSize) VALUES (5, 'CBZ', 12, 34, 20)");
                var originalId = db.QuerySingle<int>("SELECT Id FROM QualityDefinitions WHERE Quality = 5");

                Migrate(connectionString, 132);
                var definitions = db.Query<int>("SELECT Id FROM QualityDefinitions ORDER BY Quality").AsList();
                var profiles = db.Query<string>("SELECT Items FROM QualityProfiles ORDER BY Id").AsList();
                db.Execute("DELETE FROM VersionInfo WHERE Version = 132");
                Migrate(connectionString, 132);

                Assert.That(db.Query<int>("SELECT Id FROM QualityDefinitions ORDER BY Quality"), Is.EqualTo(definitions));
                Assert.That(db.Query<string>("SELECT Items FROM QualityProfiles ORDER BY Id"), Is.EqualTo(profiles));
                Assert.That(db.QuerySingle<int>("SELECT Id FROM QualityDefinitions WHERE Quality = 5 AND MinSize = 12 AND MaxSize = 34 AND PreferredSize = 20"), Is.EqualTo(originalId));
                Assert.That(db.QuerySingle<string>("SELECT Description FROM VersionInfo WHERE Version = 132"), Is.EqualTo("add_illustrated_ebook_qualities"));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Test]
        public void preserves_grouped_custom_and_malformed_profiles()
        {
            var path = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"illustrated_{Guid.NewGuid():N}.db");
            var cs = $"Data Source={path};Pooling=False";
            try
            {
                using (var db = new SqliteConnection(cs))
                {
                    db.Open();
                    // A legacy profile can contain NULL even though the native seed is NOT NULL.
                    db.Execute(@"CREATE TABLE VersionInfo (Version INTEGER PRIMARY KEY, AppliedOn TEXT, Description TEXT);
                        WITH RECURSIVE v(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM v WHERE n<131)
                        INSERT INTO VersionInfo SELECT n, CURRENT_TIMESTAMP, 'baseline' FROM v;
                        CREATE TABLE Authors (Id INTEGER PRIMARY KEY, AudiobookRootFolderPath TEXT, EbookRootFolderPath TEXT);
                        CREATE TABLE QualityDefinitions (Quality INTEGER, Title TEXT, MinSize REAL, MaxSize REAL);
                        CREATE TABLE QualityProfiles (Id INTEGER PRIMARY KEY, ProfileType INTEGER, Items TEXT, Cutoff INTEGER);
                        INSERT INTO QualityProfiles VALUES (1,2,'[{""name"":""custom"",""items"":[{""quality"":5,""allowed"":true}]},{""quality"":""bad""},null,3]',3);
                        INSERT INTO QualityProfiles VALUES (2,2,'invalid',4);
                        INSERT INTO QualityProfiles VALUES (3,2,NULL,4);
                        INSERT INTO QualityProfiles VALUES (4,1,'[]',10);
                        INSERT INTO QualityProfiles VALUES (5,2,'[ {""quality"":5}, {""quality"":6}, {""quality"":7} ]',3);");
                }

                Migrate(cs, 132);
                using var result = new SqliteConnection(cs);
                result.Open();
                var items = JsonNode.Parse(result.QuerySingle<string>("SELECT Items FROM QualityProfiles WHERE Id=1")).AsArray();
                Assert.That(items[0]["name"].GetValue<string>(), Is.EqualTo("custom"));
                Assert.That(items[0]["items"][0]["allowed"].GetValue<bool>(), Is.True);
                Assert.That(items[4]["quality"].GetValue<int>(), Is.EqualTo(6));
                Assert.That(items[4]["allowed"].GetValue<bool>(), Is.False);
                Assert.That(items[5]["allowed"].GetValue<bool>(), Is.False);
                Assert.That(result.QuerySingle<int>("SELECT Cutoff FROM QualityProfiles WHERE Id=1"), Is.EqualTo(3));
                Assert.That(result.QuerySingle<string>("SELECT Items FROM QualityProfiles WHERE Id=2"), Is.EqualTo("invalid"));
                Assert.That(result.QuerySingle<string>("SELECT Items FROM QualityProfiles WHERE Id=3"), Is.Null);
                Assert.That(result.QuerySingle<string>("SELECT Items FROM QualityProfiles WHERE Id=4"), Is.EqualTo("[]"));
                Assert.That(result.QuerySingle<string>("SELECT Items FROM QualityProfiles WHERE Id=5"), Is.EqualTo("[ {\"quality\":5}, {\"quality\":6}, {\"quality\":7} ]"));
                Assert.That(result.QuerySingle<int>("SELECT COUNT(*) FROM QualityDefinitions WHERE Quality BETWEEN 5 AND 7 AND MinSize=0 AND MaxSize IS NULL"), Is.EqualTo(3));
                Assert.That(result.QuerySingle<string>("SELECT Title FROM QualityDefinitions WHERE Quality=5"), Is.EqualTo("CBZ"));
                Assert.That(result.QuerySingle<string>("SELECT Title FROM QualityDefinitions WHERE Quality=6"), Is.EqualTo("CBR"));
                Assert.That(result.QuerySingle<string>("SELECT Title FROM QualityDefinitions WHERE Quality=7"), Is.EqualTo("CB7"));
            }
            finally
            {
                File.Delete(path);
            }
        }

        private static void Migrate(string connectionString, long version)
        {
            new MigrationController(LogManager.GetLogger(nameof(IllustratedQualityMigrationFixture)), null)
                .Migrate(connectionString, new MigrationContext(MigrationType.Main, version), DatabaseType.SQLite);
        }
    }
}
