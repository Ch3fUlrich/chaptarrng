using System;
using System.IO;
using System.Linq;
using NLog;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Extensions;
using NzbDrone.Common.Instrumentation.Extensions;
using NzbDrone.Core.Books.Commands;
using NzbDrone.Core.Books.Events;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.Organizer;
using NzbDrone.Core.RootFolders;

namespace NzbDrone.Core.Books
{
    public class MoveAuthorService : IExecute<MoveAuthorCommand>, IExecute<BulkMoveAuthorCommand>
    {
        private readonly IAuthorService _authorService;
        private readonly IBuildFileNames _filenameBuilder;
        private readonly IDiskProvider _diskProvider;
        private readonly IRootFolderWatchingService _rootFolderWatchingService;
        private readonly IDiskTransferService _diskTransferService;
        private readonly IEventAggregator _eventAggregator;
        private readonly Logger _logger;
        private readonly IRootFolderService _rootFolderService;
        private readonly IMediaFileService _mediaFileService;

        public MoveAuthorService(IAuthorService authorService,
                                 IBuildFileNames filenameBuilder,
                                 IDiskProvider diskProvider,
                                 IRootFolderWatchingService rootFolderWatchingService,
                                 IDiskTransferService diskTransferService,
                                 IEventAggregator eventAggregator,
                                 Logger logger,
                                 IRootFolderService rootFolderService,
                                 IMediaFileService mediaFileService)
        {
            _authorService = authorService;
            _filenameBuilder = filenameBuilder;
            _diskProvider = diskProvider;
            _rootFolderWatchingService = rootFolderWatchingService;
            _diskTransferService = diskTransferService;
            _eventAggregator = eventAggregator;
            _logger = logger;
            _rootFolderService = rootFolderService;
            _mediaFileService = mediaFileService;
        }

        private bool MoveSingleAuthor(
            Author author,
            string sourcePath,
            string destinationPath,
            string mediaType = null,
            int? index = null,
            int? total = null,
            Action persistMove = null)
        {
            if (index != null && total != null)
            {
                _logger.ProgressInfo("Moving {0} from '{1}' to '{2}' ({3}/{4})", author.Name, sourcePath, destinationPath, index + 1, total);
            }
            else
            {
                _logger.ProgressInfo("Moving {0} from '{1}' to '{2}'", author.Name, sourcePath, destinationPath);
            }

            if (sourcePath.PathEquals(destinationPath))
            {
                _logger.ProgressInfo("{0} is already in the specified location '{1}'.", author, destinationPath);
                return false;
            }

            try
            {
                if (string.IsNullOrWhiteSpace(sourcePath) || !_diskProvider.FolderExists(sourcePath))
                {
                    var root = string.IsNullOrWhiteSpace(sourcePath) ? null : _rootFolderService.GetBestRootFolder(sourcePath)?.Path;
                    if (root == null || !_diskProvider.FolderExists(root) ||
                        ShelfMountSafety.IsEmptyWithTrackedFiles(root, _diskProvider, _mediaFileService) || HasTrackedSourceFiles(sourcePath))
                    {
                        _logger.Warn("Cannot move author '{0}': the previous folder '{1}' is missing and its shelf or tracked files need attention.", author.Name, sourcePath);
                        return false;
                    }

                    PersistMove(author, sourcePath, destinationPath, persistMove, moveFiles: false);
                    _logger.Debug("Saved new folder for '{0}'; previous folder '{1}' does not exist.", author.Name, sourcePath);
                    return true;
                }

                if (_diskProvider.FolderExists(destinationPath) || _diskProvider.FileExists(destinationPath))
                {
                    throw new IOException($"Destination '{destinationPath}' already exists. Choose a new author folder.");
                }

                _rootFolderWatchingService.ReportFileSystemChangeBeginning(sourcePath, destinationPath);

                _diskTransferService.MoveFolderToNewPath(sourcePath, destinationPath,
                    () => PersistMove(author, sourcePath, destinationPath, persistMove, moveFiles: true));

                _logger.ProgressInfo("{0} moved successfully to {1}", author.Name, destinationPath);

                _eventAggregator.PublishEvent(new AuthorMovedEvent(author, sourcePath, destinationPath));
                return true;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or FileAlreadyExistsException)
            {
                _logger.Error(ex, "Unable to move author from '{0}' to '{1}'. {2}", sourcePath, destinationPath, ex.Message);

                RevertPathIfNeeded(author.Id, sourcePath, destinationPath, mediaType);
                return false;
            }
        }

        private bool HasTrackedSourceFiles(string sourcePath) =>
            _mediaFileService is MediaFileService concrete
                ? concrete.HasTrackedFiles(sourcePath)
                : _mediaFileService.GetFilesWithBasePath(sourcePath, null)?.Any() == true;

        private void PersistMove(Author author, string sourcePath, string destinationPath, Action persistMove, bool moveFiles)
        {
            var paths = (author.Path, author.AudiobookPath, author.EbookPath, author.AudiobookRootFolderPath, author.EbookRootFolderPath);
            try
            {
                using var operation = DatabaseAtomicOperation.Begin();
                persistMove?.Invoke();
                if (moveFiles)
                {
                    var files = _mediaFileService.GetFilesWithBasePath(sourcePath, null);
                    if (files?.Count > 0)
                    {
                        var updates = files.Select(file => file.CopyForRelocation()).ToList();
                        foreach (var file in updates)
                        {
                            file.Path = MovePath(sourcePath, destinationPath, file.Path);
                            file.ReplicaPaths = file.ReplicaPaths?.Select(path => MovePath(sourcePath, destinationPath, path)).ToList();
                        }

                        _mediaFileService.Update(updates);
                    }
                }

                operation.Complete();
            }
            catch (Exception ex)
            {
                (author.Path, author.AudiobookPath, author.EbookPath, author.AudiobookRootFolderPath, author.EbookRootFolderPath) = paths;
                throw new IOException($"Could not save the author move from '{sourcePath}' to '{destinationPath}'.", ex);
            }
        }

        private void RevertPathIfNeeded(int authorId, string sourcePath, string destinationPath, string mediaType)
        {
            var author = _authorService.GetAuthor(authorId);
            var updated = false;

            // In a dual-media-type system, bulk moves can move a non-primary folder (e.g. ebooks)
            // while author.Path still points at the primary folder (e.g. audiobooks). Only revert
            // author.Path when it was previously updated to the destination.
            if (author.Path.PathEquals(destinationPath))
            {
                author.Path = sourcePath;
                updated = true;
            }

            if (string.Equals(mediaType, "ebook", StringComparison.OrdinalIgnoreCase))
            {
                if (!string.IsNullOrWhiteSpace(author.EbookPath) && author.EbookPath.PathEquals(destinationPath))
                {
                    author.EbookPath = sourcePath;
                    updated = true;
                }
            }
            else if (string.Equals(mediaType, "audiobook", StringComparison.OrdinalIgnoreCase))
            {
                if (!string.IsNullOrWhiteSpace(author.AudiobookPath) && author.AudiobookPath.PathEquals(destinationPath))
                {
                    author.AudiobookPath = sourcePath;
                    updated = true;
                }
            }

            if (updated)
            {
                _authorService.UpdateAuthor(author);
            }
        }

        public void Execute(MoveAuthorCommand message)
        {
            var author = _authorService.GetAuthor(message.AuthorId);
            MoveSingleAuthor(author, message.SourcePath, message.DestinationPath, persistMove: () => UpdateFormatPaths(message));
        }

        private void UpdateFormatPaths(MoveAuthorCommand command)
        {
            var author = _authorService.GetAuthor(command.AuthorId);
            author.Path = MovePath(command.SourcePath, command.DestinationPath, author.Path);
            author.EbookPath = MovePath(command.SourcePath, command.DestinationPath, author.EbookPath);
            author.AudiobookPath = MovePath(command.SourcePath, command.DestinationPath, author.AudiobookPath);
            author.AudiobookRootFolderPath = command.AudiobookRootFolderPath ?? author.AudiobookRootFolderPath;
            author.EbookRootFolderPath = command.EbookRootFolderPath ?? author.EbookRootFolderPath;
            _authorService.UpdateAuthor(author);
        }

        private string MovePath(string sourcePath, string destinationPath, string formatPath)
        {
            if (formatPath.IsNullOrWhiteSpace())
            {
                return formatPath;
            }

            if (sourcePath.PathEquals(formatPath))
            {
                return destinationPath;
            }

            if (sourcePath.IsParentPath(formatPath))
            {
                return Path.Combine(destinationPath, sourcePath.GetRelativePath(formatPath));
            }

            return formatPath;
        }

        public void Execute(BulkMoveAuthorCommand message)
        {
            var authorToMove = message.Author;
            var destinationRootFolder = message.DestinationRootFolder;

            _logger.ProgressInfo("Moving {0} author to '{1}'", authorToMove.Count, destinationRootFolder);

            for (var index = 0; index < authorToMove.Count; index++)
            {
                var s = authorToMove[index];
                var author = _authorService.GetAuthor(s.AuthorId);
                var mediaType = s.MediaType.IsNullOrWhiteSpace() ? "audiobook" : s.MediaType;
                var destinationPath = Path.Combine(destinationRootFolder, _filenameBuilder.GetAuthorFolder(author, mediaType: mediaType));

                MoveSingleAuthor(author, s.SourcePath, destinationPath, mediaType, index, authorToMove.Count,
                    () => UpdateAuthorPathsAfterMove(author, s.SourcePath, destinationPath, destinationRootFolder, mediaType));
            }

            _logger.ProgressInfo("Finished moving {0} author to '{1}'", authorToMove.Count, destinationRootFolder);
        }

        private void UpdateAuthorPathsAfterMove(Author author, string sourcePath, string destinationPath, string destinationRoot, string mediaType)
        {
            author = _authorService.GetAuthor(author.Id);
            if (string.Equals(mediaType, "ebook", StringComparison.OrdinalIgnoreCase))
            {
                author.EbookPath = destinationPath;
                author.EbookRootFolderPath = destinationRoot;
            }
            else
            {
                author.AudiobookPath = destinationPath;
                author.AudiobookRootFolderPath = destinationRoot;
            }

            // Keep legacy primary Path aligned if it pointed at the moved folder.
            if (author.Path.PathEquals(sourcePath))
            {
                author.Path = destinationPath;
            }

            _authorService.UpdateAuthor(author);
        }
    }
}
