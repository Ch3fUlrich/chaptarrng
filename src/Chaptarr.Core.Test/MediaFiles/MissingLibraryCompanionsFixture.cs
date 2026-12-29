using System;
using System.Collections.Generic;
using System.Reflection;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books.Calibre;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.Events;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class MediaFileDeletionServiceFixture
    {
        [TestCase(DeleteMediaFileReason.Upgrade, false, true)]
        [TestCase(DeleteMediaFileReason.MissingFromDisk, true, true)]
        [TestCase(DeleteMediaFileReason.MissingFromDisk, false, false)]
        public void should_recycle_managed_ebook_replicas_when_delete_reason_allows_it(DeleteMediaFileReason reason, bool allowLibraryChanges, bool expectRecycle)
        {
            var recycleBinProvider = new RecordingRecycleBinProvider();
            var eventAggregator = new RecordingEventAggregator();

            var rootFolderService = new StubRootFolderService(new RootFolder
            {
                Path = "/data/media/books",
                FolderType = FolderType.Mixed
            });

            var diskProvider = DispatchProxy.Create<IDiskProvider, FileExistsOnlyDiskProviderProxy>();
            var diskProxy = (FileExistsOnlyDiskProviderProxy)(object)diskProvider;

            var replica1 = "/data/media/books/Test Author/Test Book - Narrator/Test Book.pdf";
            var replica2 = "/data/media/books/Test Author/Test Book - Narrator 2/Test Book.pdf";

            diskProxy.ExistingFiles.Add(replica1);
            diskProxy.ExistingFiles.Add(replica2);

            var config = new Mock<IConfigService>();
            config.SetupGet(value => value.AllowReplacingAndMovingLibraryFiles).Returns(allowLibraryChanges);
            var service = new MediaFileDeletionService(
                diskProvider,
                recycleBinProvider,
                DispatchProxy.Create<IMediaFileService, ThrowingProxy<IMediaFileService>>(),
                DispatchProxy.Create<IAuthorService, ThrowingProxy<IAuthorService>>(),
                config.Object,
                eventAggregator,
                rootFolderService,
                DispatchProxy.Create<ICalibreProxy, ThrowingProxy<ICalibreProxy>>(),
                LogManager.GetCurrentClassLogger());

            var bookFile = new BookFile
            {
                Path = "/data/media/books/Test Author/Test Book/Test Book.pdf",
                ReplicaPaths = new List<string> { replica1, replica2 }
            };

            service.Handle(new BookFileDeletedEvent(bookFile, reason));

            Assert.That(recycleBinProvider.DeletedFiles, Is.EquivalentTo(expectRecycle ? new[] { replica1, replica2 } : Array.Empty<string>()));
        }
    }

    public partial class MediaFileServiceDeleteFixture
    {
        [Test]
        public void missing_primary_should_keep_the_row_that_links_managed_replicas()
        {
            var repo = DispatchProxy.Create<IMediaFileRepository, MediaFileRepositoryProxy>();
            var repoProxy = (MediaFileRepositoryProxy)(object)repo;
            repoProxy.GetByIdsHandler = _ => new[]
            {
                new BookFile { Id = 11, EditionId = 7, ReplicaPaths = new List<string> { "/shelf/example/copy.epub" } }
            };

            var service = new MediaFileService(repo, new RecordingEventAggregator(),
                new RecordingIngestQueueRepository(), LogManager.GetCurrentClassLogger());

            service.DeleteMany(new List<BookFile>
            {
                new BookFile { Id = 11, EditionId = 7, Path = "/shelf/example/primary.epub" }
            }, DeleteMediaFileReason.MissingFromDisk);

            Assert.That(repoProxy.DeletedMany, Is.Empty);
        }
    }
}
