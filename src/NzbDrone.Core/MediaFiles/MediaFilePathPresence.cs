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
        internal bool HasTrackedFiles(string path)
        {
            var prefix = path.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var pattern = prefix.Replace("!", "!!").Replace("%", "!%").Replace("_", "!_") + "%";
            using var connection = _database.OpenConnection();
            return connection.ExecuteScalar<int?>(
                @"SELECT 1 FROM ""BookFiles"" WHERE ""Path"" LIKE @pattern ESCAPE '!' LIMIT 1;", new { pattern }) == 1;
        }
    }
}
