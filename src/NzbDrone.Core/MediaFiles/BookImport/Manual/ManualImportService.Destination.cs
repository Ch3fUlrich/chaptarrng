using System;
using System.Collections.Generic;
using System.IO;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.RootFolders;

namespace NzbDrone.Core.MediaFiles.BookImport.Manual
{
    public partial class ManualImportService
    {
        private static bool HasNamedAudiobookDestination(BookMediaType mediaType, string folder) =>
            mediaType == BookMediaType.Audiobook && !string.IsNullOrWhiteSpace(folder);

        private void ApplyNamedAudiobookDestination(string folder, List<ImportDecision<LocalBook>> decisions)
        {
            if (string.IsNullOrWhiteSpace(folder))
            {
                return;
            }

            if (!Path.IsPathFullyQualified(folder))
            {
                throw new InvalidOperationException("The manual audiobook destination must be an absolute library folder.");
            }

            var destination = Path.TrimEndingDirectorySeparator(Path.GetFullPath(folder));
            var root = _rootFolderService.GetBestRootFolder(destination);
            if (root == null || root.FolderType == FolderType.Ebook || !Path.GetFullPath(root.Path).IsParentPath(destination))
            {
                throw new InvalidOperationException("The manual audiobook destination must be inside a registered audiobook root folder.");
            }

            foreach (var decision in decisions)
            {
                var file = decision.Item;
                if (!decision.Approved || !MediaFileExtensions.AudioExtensions.Contains(Path.GetExtension(file.Path)))
                {
                    continue;
                }

                file.HasManualImportDestination = true;
                file.ManualImportFolder = destination;
                file.AudiobookShelfRoot = root.Path;
                if (!destination.IsParentPath(file.Path))
                {
                    file.ExistingFile = false;
                }
            }
        }
    }
}
