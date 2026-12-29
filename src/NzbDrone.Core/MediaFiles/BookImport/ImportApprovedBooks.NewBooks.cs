using System.Collections.Generic;
using System.Linq;
using System.IO;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Parser.Model;

namespace NzbDrone.Core.MediaFiles.BookImport
{
    public partial class ImportApprovedBooks
    {
        private bool RefusesLibraryChanges(LocalBook part, IEnumerable<BookFile> files, bool replaceExisting) =>
            part.IsLibraryConversion ||
            (!part.ExistingFile && (_mediaFileService.GetFileWithPath(part.Path) != null ||
                files.Any(file => (replaceExisting || file.EditionId == part.Edition?.Id) &&
                    (file.Quality == null ? file.MediaType : BookFile.DetermineMediaType(file.Quality)) == BookFile.DetermineMediaType(part.Quality))));

        private static bool IsCommittedPart(BookFile file, LocalBook part) =>
            file.EditionId == part.Edition?.Id && file.OriginalFilePath.PathEquals(part.Path) &&
            file.Size == part.Size && file.Modified == part.Modified && File.Exists(file.Path);
    }
}
