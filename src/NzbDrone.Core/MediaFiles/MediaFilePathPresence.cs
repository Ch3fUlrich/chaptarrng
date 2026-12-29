using System.IO;
using System.Linq;
using Dapper;

namespace NzbDrone.Core.MediaFiles
{
    public partial class MediaFileService
    {
        internal bool HasTrackedFiles(string path) =>
            _mediaFileRepository is MediaFileRepository repository
                ? repository.HasTrackedFiles(path)
                : _mediaFileRepository.GetFilesWithBasePath(path, null)?.Any() == true;
    }

    public partial class MediaFileRepository
    {
        internal const string TrackedPathRangeSql =
            """SELECT 1 FROM "BookFiles" WHERE "Path" >= @lower AND "Path" < @upper LIMIT 1;""";

        internal bool HasTrackedFiles(string path)
        {
            var directory = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var lower = directory + Path.DirectorySeparatorChar;
            // The separator is a single ASCII character. Its successor bounds exactly this directory's descendants.
            var upper = directory + (char)(Path.DirectorySeparatorChar + 1);
            using var connection = _database.OpenConnection();
            return connection.ExecuteScalar<int?>(TrackedPathRangeSql, new { lower, upper }) == 1;
        }
    }
}
