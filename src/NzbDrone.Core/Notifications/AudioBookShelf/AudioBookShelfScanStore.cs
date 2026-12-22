using System.Collections.Generic;
using System.Data;
using System.Linq;
using System.Text.Json;
using Dapper;
using NzbDrone.Core.Datastore;

namespace NzbDrone.Core.Notifications.AudioBookShelf
{
    public enum AudioBookShelfScanEvent
    {
        Import,
        Rename,
        Delete
    }

    public class AudioBookShelfScanBatch
    {
        public int DefinitionId { get; set; }
        public string LibraryId { get; set; }
        public string LibraryKey { get; set; }
        public int Imports { get; set; }
        public int Renames { get; set; }
        public int Deletes { get; set; }
        public string Samples { get; set; }

        public int Count => Imports + Renames + Deletes;
        public IEnumerable<int> BookIds => ReadSamples().Where(x => !x.IsAuthor).Select(x => x.Id).Order();
        public IEnumerable<int> AuthorIds => ReadSamples().Where(x => x.IsAuthor).Select(x => x.Id).Order();

        internal record Sample(int Id, bool IsAuthor, int EventNumber);

        internal List<Sample> ReadSamples() => JsonSerializer.Deserialize<List<Sample>>(Samples);
    }

    public class AudioBookShelfScanStore
    {
        private const string Key = """ "DefinitionId" = @DefinitionId AND "LibraryKey" = @LibraryKey """;
        private readonly IMainDatabase _database;

        public AudioBookShelfScanStore(IMainDatabase database) => _database = database;

        public void Record(int definitionId, string libraryId, AudioBookShelfScanEvent kind, IEnumerable<int> bookIds, int? authorId)
        {
            using var db = _database.OpenConnection();
            using var tx = db.BeginTransaction();
            var batch = db.QuerySingle<AudioBookShelfScanBatch>("""
                INSERT INTO "AudioBookShelfScanBatches"
                    ("DefinitionId", "LibraryKey", "LibraryId", "Imports", "Renames", "Deletes", "Samples")
                VALUES (@DefinitionId, @LibraryKey, @LibraryId, @Imports, @Renames, @Deletes, '[]')
                ON CONFLICT ("DefinitionId", "LibraryKey") DO UPDATE SET
                    "Imports" = "AudioBookShelfScanBatches"."Imports" + excluded."Imports",
                    "Renames" = "AudioBookShelfScanBatches"."Renames" + excluded."Renames",
                    "Deletes" = "AudioBookShelfScanBatches"."Deletes" + excluded."Deletes"
                RETURNING *
                """, new
            {
                DefinitionId = definitionId,
                LibraryKey = libraryId.ToUpperInvariant(),
                LibraryId = libraryId,
                Imports = kind == AudioBookShelfScanEvent.Import ? 1 : 0,
                Renames = kind == AudioBookShelfScanEvent.Rename ? 1 : 0,
                Deletes = kind == AudioBookShelfScanEvent.Delete ? 1 : 0
            }, tx);

            var latest = bookIds.Select(id => new AudioBookShelfScanBatch.Sample(id, false, batch.Count))
                .Append(new AudioBookShelfScanBatch.Sample(authorId.GetValueOrDefault(), true, batch.Count));
            var samples = batch.ReadSamples().Concat(latest).Where(x => x.Id > 0).GroupBy(x => x.IsAuthor)
                .SelectMany(group => group.Reverse().DistinctBy(x => x.Id).Take(20).Reverse());
            WriteSamples(db, tx, batch, samples);
            tx.Commit();
        }

        public List<AudioBookShelfScanBatch> Pending()
        {
            using var db = _database.OpenConnection();
            return db.Query<AudioBookShelfScanBatch>("""SELECT * FROM "AudioBookShelfScanBatches" """).AsList();
        }

        // Acknowledge the snapshot and retain events recorded while ABS was scanning.
        public void Complete(AudioBookShelfScanBatch snapshot, bool drop = false)
        {
            using var db = _database.OpenConnection();
            using var tx = db.BeginTransaction();
            var batch = drop ? null : db.QuerySingleOrDefault<AudioBookShelfScanBatch>("""
                UPDATE "AudioBookShelfScanBatches" SET
                    "Imports" = "Imports" - @Imports,
                    "Renames" = "Renames" - @Renames,
                    "Deletes" = "Deletes" - @Deletes
                WHERE
                """ + Key + " RETURNING *", snapshot, tx);

            if (drop || batch?.Count == 0)
            {
                db.Execute("""DELETE FROM "AudioBookShelfScanBatches" WHERE """ + Key, snapshot, tx);
            }
            else if (batch != null)
            {
                WriteSamples(db, tx, batch, batch.ReadSamples().Where(x => x.EventNumber > snapshot.Count)
                    .Select(x => x with { EventNumber = x.EventNumber - snapshot.Count }));
            }

            tx.Commit();
        }

        private static void WriteSamples(IDbConnection db, IDbTransaction tx, AudioBookShelfScanBatch batch, IEnumerable<AudioBookShelfScanBatch.Sample> samples)
        {
            db.Execute("""UPDATE "AudioBookShelfScanBatches" SET "Samples" = @Samples WHERE """ + Key,
                new { batch.DefinitionId, batch.LibraryKey, Samples = JsonSerializer.Serialize(samples) }, tx);
        }
    }
}
