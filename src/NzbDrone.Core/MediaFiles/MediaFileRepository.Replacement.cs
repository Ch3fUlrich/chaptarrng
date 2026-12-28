using System.Collections.Generic;
using System.Linq;

namespace NzbDrone.Core.MediaFiles
{
    public partial class MediaFileRepository
    {
        public void ReplaceMany(List<BookFile> filesToAdd, List<BookFile> filesToDelete)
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

    }
}
