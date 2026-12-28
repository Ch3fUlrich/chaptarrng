using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Abstractions;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Common.Serializer;
using NzbDrone.Core.Books;
using NzbDrone.Core.Books.Services;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.TrackedDownloads;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.MediaFiles.BookImport.Manual;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles.BookImport
{
    public partial class ManualImportGroupedExecutionFixture
    {
        [TestCase(false, false)]
        [TestCase(true, false)]
        [TestCase(true, true)]
        public void manual_import_that_imports_nothing_should_report_unsuccessful_with_the_reason(bool selectLocalDestination, bool namedFolder)
        {
            var root = new RootFolder { Id = 1, Path = "/library" };
            var author = new Author
            {
                Id = 42,
                Name = "Example Writer",
                Path = "/library/Example Writer",
                HardcoverAuthorId = "hc:123"
            };
            var edition = new Edition
            {
                Id = 22002,
                BookId = 2202,
                Title = "Cloud Orchard",
                ForeignEditionId = "gr:229391768",
                ReadingFormatId = 2
            };
            var book = new Book
            {
                Id = 2202,
                AuthorId = author.Id,
                Author = author,
                Title = "Cloud Orchard",
                HardcoverBookId = "hc:223021",
                MediaType = BookMediaType.Audiobook,
                Editions = new List<Edition> { edition }
            };

            var diskProvider = DispatchProxy.Create<IDiskProvider, DiskProviderProxy>();
            var rootFolders = DispatchProxy.Create<IRootFolderService, RootFolderServiceProxy>();
            ((RootFolderServiceProxy)(object)rootFolders).Root = root;
            var rootSettings = DispatchProxy.Create<IRootFolderSettingsResolver, RootFolderSettingsProxy>();
            var tags = DispatchProxy.Create<IMetadataTagService, MetadataTagServiceProxy>();
            var authors = DispatchProxy.Create<IAuthorService, AuthorServiceProxy>();
            ((AuthorServiceProxy)(object)authors).Author = author;
            var books = DispatchProxy.Create<IBookService, BookServiceProxy>();
            ((BookServiceProxy)(object)books).Book = book;
            var editions = DispatchProxy.Create<IEditionService, EditionServiceProxy>();
            ((EditionServiceProxy)(object)editions).Edition = edition;
            var authorLibrary = DispatchProxy.Create<IAuthorLibraryService, AuthorLibraryServiceProxy>();
            var matcher = new FileMatchingServiceStub(author, book, edition);
            var importer = new ImportApprovedBooksStub { ReturnRejections = true };
            var reporter = new RecordingResultReporter();
            var trackedDownloads = DispatchProxy.Create<ITrackedDownloadService, TrackedDownloadServiceProxy>();

            var service = new ManualImportService(
                diskProvider,
                null,
                rootFolders,
                null,
                null,
                authors,
                books,
                editions,
                authorLibrary,
                rootSettings,
                null,
                matcher,
                null,
                tags,
                importer,
                null,
                trackedDownloads,
                null,
                null,
                null,
                null,
                null,
                LogManager.GetCurrentClassLogger(),
                reporter);

            var files = Enumerable.Range(1, 1)
                .Select(number => new ManualImportFile
                {
                    Path = $"/library/Example Writer/Cloud Orchard/chapter-{number}.mp3",
                    AuthorId = selectLocalDestination ? author.Id : 0,
                    BookId = selectLocalDestination ? book.Id : 0,
                    EditionId = selectLocalDestination ? edition.Id : 0,
                    ForeignAuthorId = "hc:123",
                    ForeignAuthorName = author.Name,
                    ForeignBookId = "hc:1987747",
                    ForeignBookTitle = book.Title,
                    ForeignEditionId = edition.ForeignEditionId,
                    ForeignEditionTitle = edition.Title,
                    Quality = new QualityModel(Quality.MP3)
                })
                .ToList();

            var destination = namedFolder ? Path.GetFullPath(Path.Combine(root.Path, "Example Folder")) : null;
            service.Execute(new ManualImportCommand
            {
                Files = files,
                DestinationFolder = destination,
                ImportMode = ImportMode.Move
            });

            Assert.That(importer.Decisions.Single().Item.HasManualImportDestination, Is.EqualTo(namedFolder));
            Assert.That(importer.Decisions.Single().Item.ManualImportFolder, Is.EqualTo(destination));
            Assert.That(importer.Decisions, Has.Count.EqualTo(1));
            Assert.That(reporter.Results, Is.EqualTo(new[] { CommandResult.Unsuccessful }),
                "a manual import that imported no files must not finish as a success");
        }

    }
}
