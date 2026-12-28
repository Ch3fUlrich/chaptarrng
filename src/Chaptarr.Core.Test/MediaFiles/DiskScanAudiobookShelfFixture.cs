using System.Collections.Generic;
using System.IO;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.MediaFiles.Commands;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.ProgressMessaging;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class DiskScanAudiobookShelfFixture
    {
        private CommandModel _previousCommand;

        [SetUp]
        public void SetUp()
        {
            _previousCommand = ProgressMessageContext.CommandModel;
            ProgressMessageContext.CommandModel = new CommandModel { Id = 42, Status = CommandStatus.Started };
        }

        [TearDown]
        public void TearDown()
        {
            ProgressMessageContext.CommandModel = _previousCommand;
        }

        [TestCase(true, false)]
        [TestCase(false, false)]
        [TestCase(false, true)]
        public void alternate_shelf_cleanup_requires_enumerating_its_folder(bool fileExists, bool unmounted)
        {
            var own = new RootFolder { Id = 1, Path = @"C:\en".AsOsAgnostic(), FolderType = FolderType.Audiobook };
            var other = new RootFolder { Id = 2, Path = @"C:\de".AsOsAgnostic(), FolderType = FolderType.Audiobook };
            var author = new Author { Id = 15, AudiobookRootFolderPath = own.Path, Path = Path.Combine(own.Path, "Iris North") };
            var folder = Path.Combine(other.Path, "Iris North");
            var file = new BookFile { Id = 8, EditionId = 22, MediaType = "audiobook", Path = Path.Combine(folder, "Aster.m4b") };
            var ownFile = new BookFile { Id = 9, EditionId = 24, MediaType = "audiobook", Path = Path.Combine(author.Path, "Iris.m4b") };
            var roots = new Mock<IRootFolderService>();
            roots.Setup(x => x.All()).Returns(new List<RootFolder> { own, other });
            roots.Setup(x => x.GetBestRootFolder(own.Path)).Returns(own);
            roots.Setup(x => x.GetBestRootFolder(author.Path)).Returns(own);
            roots.Setup(x => x.GetBestRootFolder(folder)).Returns(other);
            var media = new Mock<IMediaFileService>();
            media.Setup(x => x.GetMappedFilePathEvidenceByAuthor(author.Id, "audiobook")).Returns(new List<BookFile> { file });
            media.Setup(x => x.GetFilesWithBasePath(folder, null)).Returns(new List<BookFile> { file });
            media.Setup(x => x.GetFilesWithBasePath(own.Path, null)).Returns(new List<BookFile> { ownFile });
            media.Setup(x => x.GetFilesWithBasePath(author.Path, null)).Returns(new List<BookFile> { ownFile });
            media.Setup(x => x.GetFileWithPath(It.IsAny<List<string>>()))
                .Returns((List<string> paths) => new List<BookFile> { ownFile, file }.FindAll(row => paths.Contains(row.Path)));
            var disk = Mock.Of<IDiskProvider>(x => x.FolderExists(It.IsAny<string>()) &&
                x.GetDirectories(other.Path) == new List<string> { folder } && x.FileExistsCanonical(file.Path) == fileExists);
            if (unmounted)
            {
                Mock.Get(disk).Setup(x => x.FolderExists(folder)).Returns(false);
                Mock.Get(disk).Setup(x => x.FolderEmpty(other.Path)).Returns(true);
                media.Setup(x => x.GetFilesWithBasePath(other.Path, null)).Returns(new List<BookFile> { file });
            }

            var command = ProgressMessageContext.CommandModel;
            var orchestrator = new Mock<IImportOrchestrator>();
            orchestrator.Setup(x => x.ProcessFilesAsync(It.IsAny<string>(), It.IsAny<RootFolder>(), command.Id, null, FilterFilesType.Known))
                .ReturnsAsync(new OrchestratorImportResult { CleanupSafe = true, ScannedFilePaths = new() { ownFile.Path } });
            orchestrator.Setup(x => x.ProcessFilesAsync(folder, other, command.Id, null, FilterFilesType.Known))
                .ReturnsAsync(new OrchestratorImportResult { CleanupSafe = true, ScannedFilePaths = fileExists ? new() { file.Path } : new() });
            var config = Mock.Of<IConfigService>(x => x.AudiobookShelfRoutingMode == AudiobookShelfRoutingMode.Enforce &&
                x.AudiobookShelfRootFolderIds == "1,2");
            var authors = Mock.Of<IAuthorService>(x => x.GetAuthors(It.IsAny<List<int>>()) == new List<Author>());
            var logger = LogManager.GetCurrentClassLogger();
            var queue = new Mock<IManageCommandQueue>(MockBehavior.Strict);
            queue.Setup(x => x.Get(command.Id)).Returns(command);
            var subject = new DiskScanService(config, disk, null, null, media.Object, null, null, orchestrator.Object,
                authors, roots.Object, new MediaFileTableCleanupService(media.Object, disk, logger), queue.Object, Mock.Of<IEventAggregator>(), logger);

            subject.ScanRootFolder(own.Path, cancellationToken: CancellationToken.None);
            media.Verify(x => x.GetFilesWithBasePath(own.Path, null), Times.Once);
            media.Verify(x => x.GetFilesWithBasePath(folder, null), Times.Never);
            media.Verify(x => x.DeleteMany(It.IsAny<List<BookFile>>(), It.IsAny<DeleteMediaFileReason>()), Times.Never);

            subject.Scan(author);
            orchestrator.Verify(x => x.ProcessFilesAsync(folder, other, command.Id, null, FilterFilesType.Known), unmounted ? Times.Never() : Times.Once());
            media.Verify(x => x.DeleteMany(It.Is<List<BookFile>>(files => files.Count == 1 && files[0] == file),
                DeleteMediaFileReason.MissingFromDisk), fileExists || unmounted ? Times.Never() : Times.Once());
            if (fileExists)
            {
                subject.Execute(new RescanFoldersCommand(new List<string> { folder }, FilterFilesType.Known, new List<int> { author.Id }));
                media.Verify(x => x.DeleteMany(It.IsAny<List<BookFile>>(), It.IsAny<DeleteMediaFileReason>()), Times.Never);
            }

            queue.Verify(x => x.Get(command.Id), Times.AtLeastOnce);
            media.Verify(x => x.AddMany(It.IsAny<List<BookFile>>()), Times.Never);
            media.Verify(x => x.Update(It.IsAny<BookFile>()), Times.Never);
        }
    }
}
