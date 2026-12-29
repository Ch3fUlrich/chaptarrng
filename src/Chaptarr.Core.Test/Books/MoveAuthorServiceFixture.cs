using System;
using System.Collections.Generic;
using System.IO;
using Moq;
using NUnit.Framework;
using NLog;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Books.Commands;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.Organizer;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.Books
{
    [TestFixture]
    public class MoveAuthorServiceFixture
    {
        private Mock<IAuthorService> _authorService;
        private Mock<IBuildFileNames> _filenameBuilder;
        private Mock<IDiskProvider> _diskProvider;
        private Mock<IRootFolderWatchingService> _rootFolderWatchingService;
        private Mock<IDiskTransferService> _diskTransferService;
        private Mock<IEventAggregator> _eventAggregator;
        private MoveAuthorService _service;
        private Mock<IRootFolderService> _roots;
        private Mock<IMediaFileService> _files;
        private string _sourceRoot;
        private Author _author;
        private string _sourcePath;
        private string _destinationPath;

        [SetUp]
        public void Setup()
        {
            _sourceRoot = Path.Combine(Path.GetTempPath(), "example-author-source-root");
            _sourcePath = Path.Combine(_sourceRoot, "Example Author");
            _destinationPath = Path.Combine(Path.GetTempPath(), "chaptarr-author-destination");
            _author = new Author
            {
                Id = 7,
                Name = "Example Author",
                // The edit request stores the new primary path before the queued move runs.
                Path = _destinationPath,
                EbookPath = Path.Combine(_sourcePath, "ebooks"),
                AudiobookPath = _sourcePath
            };

            _authorService = new Mock<IAuthorService>();
            _authorService.Setup(service => service.GetAuthor(_author.Id)).Returns(_author);

            _filenameBuilder = new Mock<IBuildFileNames>();
            _diskProvider = new Mock<IDiskProvider>();
            _diskProvider.Setup(provider => provider.FolderExists(_sourcePath)).Returns(true);
            _diskProvider.Setup(provider => provider.FolderExists(_sourceRoot)).Returns(true);
            _roots = new Mock<IRootFolderService>();
            _roots.Setup(service => service.GetBestRootFolder(_sourcePath)).Returns(new RootFolder { Path = _sourceRoot });
            _files = new Mock<IMediaFileService>();
            _files.Setup(service => service.GetFilesWithBasePath(_sourcePath, null)).Returns(new List<BookFile>());
            _rootFolderWatchingService = new Mock<IRootFolderWatchingService>();
            _diskTransferService = new Mock<IDiskTransferService>();
            _diskTransferService
                .Setup(service => service.MoveFolderToNewPath(_sourcePath, _destinationPath, It.IsAny<Action>()))
                .Returns((string _, string _, Action commit) =>
                {
                    commit();
                    return TransferMode.Move;
                });
            _eventAggregator = new Mock<IEventAggregator>();

            _service = new MoveAuthorService(
                _authorService.Object,
                _filenameBuilder.Object,
                _diskProvider.Object,
                _rootFolderWatchingService.Object,
                _diskTransferService.Object,
                _eventAggregator.Object,
                LogManager.GetCurrentClassLogger(), _roots.Object, _files.Object);
        }

        [Test]
        public void should_update_format_paths_after_a_single_author_move()
        {
            _author.Path = _sourcePath;
            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath
            });

            Assert.Multiple(() =>
            {
                Assert.That(_author.Path, Is.EqualTo(_destinationPath));
                Assert.That(_author.EbookPath, Is.EqualTo(Path.Combine(_destinationPath, "ebooks")));
                Assert.That(_author.AudiobookPath, Is.EqualTo(_destinationPath));
            });

            _authorService.Verify(service => service.UpdateAuthor(_author), Times.Once);
        }

        [Test]
        public void should_preserve_format_paths_outside_the_moved_folder()
        {
            var separateEbookPath = Path.Combine(Path.GetTempPath(), "separate-ebook-library", "author");
            _author.EbookPath = separateEbookPath;
            _author.AudiobookPath = Path.Combine(_sourcePath, "audiobooks");

            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath
            });

            Assert.Multiple(() =>
            {
                Assert.That(_author.EbookPath, Is.EqualTo(separateEbookPath));
                Assert.That(_author.AudiobookPath, Is.EqualTo(Path.Combine(_destinationPath, "audiobooks")));
            });
        }

        [Test]
        public void should_refuse_an_occupied_author_folder_before_moving_any_files()
        {
            _diskProvider.Setup(provider => provider.FolderExists(_destinationPath)).Returns(true);

            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath
            });

            Assert.That(_author.Path, Is.EqualTo(_sourcePath));
            Assert.That(_author.AudiobookPath, Is.EqualTo(_sourcePath));
            _diskTransferService.Verify(service => service.MoveFolderToNewPath(_sourcePath, _destinationPath, It.IsAny<Action>()), Times.Never);
            _eventAggregator.Verify(service => service.PublishEvent(It.IsAny<NzbDrone.Core.Books.Events.AuthorMovedEvent>()), Times.Never);
        }

        [Test]
        public void should_revert_primary_path_and_keep_format_paths_when_move_fails()
        {
            _diskTransferService
                .Setup(service => service.MoveFolderToNewPath(_sourcePath, _destinationPath, It.IsAny<Action>()))
                .Throws(new IOException("move failed"));

            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath
            });

            Assert.Multiple(() =>
            {
                Assert.That(_author.Path, Is.EqualTo(_sourcePath));
                Assert.That(_author.EbookPath, Is.EqualTo(Path.Combine(_sourcePath, "ebooks")));
                Assert.That(_author.AudiobookPath, Is.EqualTo(_sourcePath));
            });

            _authorService.Verify(service => service.UpdateAuthor(_author), Times.Once);
        }

        [TestCase(false, false)]
        [TestCase(true, true)]
        public void missing_source_is_held_when_its_root_is_unavailable_or_files_are_tracked(bool rootExists, bool tracked)
        {
            _author.Path = _sourcePath;
            _author.AudiobookRootFolderPath = _sourceRoot;
            _diskProvider.Setup(provider => provider.FolderExists(_sourcePath)).Returns(false);
            _diskProvider.Setup(provider => provider.FolderExists(_sourceRoot)).Returns(rootExists);
            if (tracked)
            {
                _files.Setup(service => service.GetFilesWithBasePath(_sourcePath, null))
                    .Returns(new List<BookFile> { new BookFile { Path = Path.Combine(_sourcePath, "Part.m4b") } });
            }

            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath,
                AudiobookRootFolderPath = Path.GetDirectoryName(_destinationPath)
            });

            Assert.That(_author.Path, Is.EqualTo(_sourcePath));
            Assert.That(_author.AudiobookRootFolderPath, Is.EqualTo(_sourceRoot));
            _authorService.Verify(service => service.UpdateAuthor(It.IsAny<Author>()), Times.Never);
        }

        [Test]
        public void a_missing_source_still_saves_the_new_root_and_both_format_paths()
        {
            _author.Path = _sourcePath;
            _diskProvider.Setup(provider => provider.FolderExists(_sourcePath)).Returns(false);
            var newRoot = Path.GetDirectoryName(_destinationPath);

            _service.Execute(new MoveAuthorCommand
            {
                AuthorId = _author.Id,
                SourcePath = _sourcePath,
                DestinationPath = _destinationPath,
                AudiobookRootFolderPath = newRoot,
                EbookRootFolderPath = newRoot
            });

            Assert.Multiple(() =>
            {
                Assert.That(_author.Path, Is.EqualTo(_destinationPath));
                Assert.That(_author.AudiobookRootFolderPath, Is.EqualTo(newRoot));
                Assert.That(_author.EbookRootFolderPath, Is.EqualTo(newRoot));
                Assert.That(_author.EbookPath, Is.EqualTo(Path.Combine(_destinationPath, "ebooks")));
            });
            _diskTransferService.Verify(service => service.MoveFolderToNewPath(It.IsAny<string>(), It.IsAny<string>(), It.IsAny<Action>()), Times.Never);
        }
    }
}
