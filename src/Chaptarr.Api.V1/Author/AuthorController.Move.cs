using Chaptarr.Http.REST;
using Chaptarr.Http.Middleware;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books.Commands;
using NzbDrone.Core.Messaging.Commands;
using AuthorModel = NzbDrone.Core.Books.Author;

namespace Chaptarr.Api.V1.Author
{
    public partial class AuthorController
    {
        private (AuthorModel Model, MoveAuthorCommand Move) ApplyAuthorEdit(AuthorResource resource, AuthorModel author,
            ReadarrFacadeContext facadeContext, bool moveFiles, IConfigService config)
        {
            var oldPaths = (author.Path, author.AudiobookPath, author.EbookPath, author.AudiobookRootFolderPath, author.EbookRootFolderPath);
            var model = resource.ToModel(author, facadeContext);
            if (!moveFiles || oldPaths.Path.PathEquals(model.Path))
            {
                return (model, null);
            }

            if (config?.AllowReplacingAndMovingLibraryFiles != true)
            {
                throw new BadRequestException(LibraryFileChanges.DisabledMessage);
            }

            var root = _rootFolderService?.GetBestRootFolder(model.Path)?.Path;
            var move = new MoveAuthorCommand
            {
                AuthorId = author.Id,
                SourcePath = oldPaths.Path,
                DestinationPath = model.Path,
                AudiobookRootFolderPath = MovesWith(oldPaths.Path, oldPaths.AudiobookPath) ? root ?? model.AudiobookRootFolderPath : null,
                EbookRootFolderPath = MovesWith(oldPaths.Path, oldPaths.EbookPath) ? root ?? model.EbookRootFolderPath : null,
                Trigger = CommandTrigger.Manual
            };

            (model.Path, model.AudiobookPath, model.EbookPath, model.AudiobookRootFolderPath, model.EbookRootFolderPath) = oldPaths;
            return (model, move);
        }

        private static bool MovesWith(string source, string path) =>
            !string.IsNullOrWhiteSpace(source) && !string.IsNullOrWhiteSpace(path) &&
            (source.PathEquals(path) || source.IsParentPath(path));
    }
}
