using System.IO;
using Dapper;
using NzbDrone.Core.Datastore;

namespace NzbDrone.Core.MediaFiles
{
    public partial class MediaFileService
    {
        internal BookFile GetTrackedUpgradeFile(string path) =>
            _mediaFileRepository is MediaFileRepository repository
                ? repository.GetTrackedUpgradeFile(path)
                : _mediaFileRepository.GetFileWithPath(path);
    }

    public partial class MediaFileRepository
    {
        internal BookFile GetTrackedUpgradeFile(string path)
        {
            // A replica belongs to its primary row even though the primary Path index cannot see it.
            var file = GetFileWithPath(path);
            if (file != null || MediaFileExtensions.AudioExtensions.Contains(Path.GetExtension(path)))
            {
                return file;
            }

            const string sqlite = """
                SELECT "Id", "Size", "Modified", "EditionId" FROM "BookFiles"
                WHERE "MediaType" = 'ebook' AND "ReplicaPaths" IS NOT NULL AND "ReplicaPaths" != '[]'
                    AND EXISTS (SELECT 1 FROM json_each("ReplicaPaths") WHERE value = @path COLLATE BINARY)
                LIMIT 1;
                """;
            const string postgres = """
                SELECT "Id", "Size", "Modified", "EditionId" FROM "BookFiles"
                WHERE "MediaType" = 'ebook' AND "ReplicaPaths" IS NOT NULL AND "ReplicaPaths" != '[]'
                    AND EXISTS (SELECT 1 FROM jsonb_array_elements_text("ReplicaPaths"::jsonb) AS replica(value)
                        WHERE replica.value = @path COLLATE "C")
                LIMIT 1;
                """;
            using var connection = _database.OpenConnection();
            return connection.QueryFirstOrDefault<BookFile>(_database.DatabaseType == DatabaseType.SQLite ? sqlite : postgres, new { path });
        }
    }
}
