using System;
using System.Collections.Generic;
using System.Linq;
using Dapper;

namespace NzbDrone.Core.MediaFiles
{
    public partial class MediaFileRepository
    {
        public void ReplaceMany(List<BookFile> filesToAdd, List<BookFile> filesToDelete)
            => ReplaceMany(filesToAdd, filesToDelete, null);

        internal void ReplaceMany(List<BookFile> filesToAdd, List<BookFile> filesToDelete, Guid? upgradeId)
        {
            filesToAdd ??= new List<BookFile>();
            filesToDelete ??= new List<BookFile>();

            if (filesToAdd.Any(file => file == null || file.Id < 0))
            {
                throw new System.InvalidOperationException("Replacement requires valid BookFile rows");
            }

            var inserts = filesToAdd.Where(file => file.Id == 0).ToList();
            var updates = filesToAdd.Where(file => file.Id > 0).ToList();
            var updatedIds = updates.Select(file => file.Id).ToHashSet();
            var deletedIds = filesToDelete
                .Where(file => file?.Id > 0 && !updatedIds.Contains(file.Id))
                .Select(file => file.Id)
                .Distinct()
                .ToList();

            using var conn = _database.OpenConnection();
            using var transaction = conn.BeginTransaction();

            try
            {
                DeleteMany(deletedIds, conn, transaction);
                foreach (var file in updates)
                {
                    UpdateExistingInTransaction(file, conn, transaction);
                }

                InsertMany(inserts, conn, transaction);
                if (upgradeId is { } id)
                {
                    conn.Execute("""INSERT INTO "Config" ("Key", "Value") VALUES (@key, 'committed');""",
                        new { key = UpgradeKey(id) }, transaction);
                }

                transaction.Commit();
            }
            catch
            {
                try
                {
                    transaction.Rollback();
                }
                catch
                {
                    // The original persistence exception is the useful failure.
                }

                // InsertMany assigns generated IDs before the caller commits. A rolled-back
                // replacement must remain retryable as a set of new rows.
                foreach (var file in inserts)
                {
                    file.Id = 0;
                }

                throw;
            }
        }

        internal bool HasUpgradeCommit(Guid id)
        {
            using var connection = _database.OpenConnection();
            return connection.ExecuteScalar<int?>("""SELECT 1 FROM "Config" WHERE "Key" = @key;""",
                new { key = UpgradeKey(id) }) == 1;
        }

        internal void ClearUpgradeCommit(Guid id)
        {
            using var connection = _database.OpenConnection();
            connection.Execute("""DELETE FROM "Config" WHERE "Key" = @key;""", new { key = UpgradeKey(id) });
        }

        // An internal transaction receipt bridges the gap between the DB commit and the journal flush.
        private static string UpgradeKey(Guid id) => $"book-upgrade-{id:N}";
    }
}
