using System.Collections.Generic;
using System.Threading.Tasks;

namespace NzbDrone.Core.MediaFiles.BookImport.Services
{
    public partial class BookImportService
    {
        public Task<BookImportFileResult> ImportExistingFileAsync(string path, int bookId, int? editionId, string quality, System.Collections.Generic.Dictionary<string, System.Collections.Generic.List<string>> tags)
        {
            return ImportExistingFileAsync(path, bookId, editionId, quality, tags, durationSeconds: null, provenance: null);
        }

        public Task<BookImportFileResult> ImportExistingFileAsync(string path, int bookId, int? editionId, string quality, System.Collections.Generic.Dictionary<string, System.Collections.Generic.List<string>> tags, int? durationSeconds)
        {
            return ImportExistingFileAsync(path, bookId, editionId, quality, tags, durationSeconds, provenance: null);
        }

        public Task<BookImportFileResult> ImportExistingFileAsync(
            string path,
            int bookId,
            int? editionId,
            string quality,
            Dictionary<string, List<string>> tags,
            int? durationSeconds,
            MatchProvenance provenance)
        {
            return ImportExistingFileAsync(
                new DiscoveredFileWithMetadata
                {
                    Path = path,
                    AllTags = tags,
                    DurationSeconds = durationSeconds
                },
                bookId,
                editionId,
                quality,
                provenance);
        }
    }
}
