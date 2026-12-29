using System.Collections.Generic;
using System.Linq;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private bool RefusesLibraryChanges(LocalBook part, List<BookFile> files, bool replaceExisting) =>
            part.IsLibraryConversion ||
            (!part.ExistingFile && (_mediaFileService.GetFileWithPath(part.Path) != null ||
                files.Any(file => (replaceExisting || file.EditionId == part.Edition?.Id) &&
                    (file.Quality == null ? file.MediaType : BookFile.DetermineMediaType(file.Quality)) == BookFile.DetermineMediaType(part.Quality))));
    }
}
