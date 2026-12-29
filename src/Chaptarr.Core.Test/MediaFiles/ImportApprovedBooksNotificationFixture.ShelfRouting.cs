using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Books.Events;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.CustomFormats;
using NzbDrone.Core.Download;
using NzbDrone.Core.Extras;
using NzbDrone.Core.History;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.MediaFiles.Events;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Organizer;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Profiles;
using NzbDrone.Core.Profiles.Qualities;
using NzbDrone.Core.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksNotificationFixture
    {
        [TestCase(false, true, ImportResultType.Skipped)]
        [TestCase(true, true, ImportResultType.Imported)]
        [TestCase(true, false, ImportResultType.Imported)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce)]
        [TestCase(true, true, ImportResultType.Rejected, AudiobookShelfRoutingMode.Enforce, "fra")]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce, "fra", true)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce, "eng")]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce, "eng", false, false)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce, "eng", false, true)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.LogOnly, "deu", false, null, true)]
        [TestCase(true, true, ImportResultType.Rejected, AudiobookShelfRoutingMode.Enforce, "deu", false, null, true)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.LogOnly, "deu", false, null, false, true)]
        [TestCase(true, true, ImportResultType.Imported, AudiobookShelfRoutingMode.Enforce, "deu", false, null, false, false, true)]
        [TestCase(true, true, ImportResultType.Skipped, AudiobookShelfRoutingMode.Enforce, "fra", true, null, false, true)]
        public void manual_grab_override_should_survive_profile_import_gates(bool downloadForced, bool hasQualityProfile, ImportResultType expectedResult,
            AudiobookShelfRoutingMode mode = AudiobookShelfRoutingMode.LogOnly, string language = "deu", bool explicitDestination = false, bool? additionalFormat = null, bool routingFailure = false, bool blankAuthorRoot = false, bool nestedAuthorFolder = false)
        {
            var format = new CustomFormat
            {
                Id = 77,
                Name = "No Audio Plays",
                BuiltInKey = BuiltInCustomFormats.DramatizedAudioKey
            };
            var qualityProfile = new QualityProfile
            {
                Id = 1,
                Name = "Reject Dramatized",
                ProfileType = ProfileType.Audiobook,
                MinFormatScore = 0,
                UpgradeAllowed = true,
                Items = new List<QualityProfileQualityItem>
                {
                    new() { Allowed = !downloadForced, Quality = Quality.M4B }
                },
                FormatItems = new List<ProfileFormatItem>
                {
                    new() { Format = format, Score = -100 }
                }
            };

            var ownRoot = Path.GetFullPath("/audiobooks");
            var authorFolder = nestedAuthorFolder ? Path.Combine("B", "Butcher, Jim") : "Butcher, Jim";
            var author = new Author
            {
                Id = 57,
                Name = "Jim Butcher",
                AudiobookRootFolderPath = blankAuthorRoot ? "" : ownRoot,
                AudiobookPath = Path.Combine(ownRoot, authorFolder),
                AudiobookQualityProfileId = hasQualityProfile ? qualityProfile.Id : null,
                AudiobookQualityProfile = hasQualityProfile ? qualityProfile : null
            };

            var book = new Book
            {
                Id = 3076,
                AuthorId = author.Id,
                Author = author,
                Title = "Storm Front",
                CleanTitle = "stormfront",
                MediaType = BookMediaType.Audiobook
            };

            var edition = new Edition
            {
                Id = 12387,
                BookId = book.Id,
                Book = book,
                Title = "Storm Front",
                Monitored = true,
                IsEbook = false,
                ReadingFormatId = 2,
                Language = language,
                NarratorNames = new List<string> { "James Marsters" }
            };

            var mediaFileService = new StubMediaFileService();
            var metadataTagService = new StubMetadataTagService();
            var mediaInfoExtractor = new StubMediaInfoExtractor();
            var eventAggregator = new CapturingEventAggregator();
            var formatCalculationService = new StubCustomFormatCalculationService(format);
            var mover = new StubMoveBookFiles { DestinationPath = "/audiobooks/Jim Butcher/Storm Front/Storm Front.m4b" };

            var bookService = DispatchProxy.Create<IBookService, BookServiceProxy>();
            ((BookServiceProxy)(object)bookService).Book = book;

            var authorService = DispatchProxy.Create<IAuthorService, AuthorServiceProxy>();
            ((AuthorServiceProxy)(object)authorService).Author = author;

            var editionService = DispatchProxy.Create<IEditionService, EditionServiceProxy>();
            ((EditionServiceProxy)(object)editionService).Edition = edition;
            ((EditionServiceProxy)(object)editionService).EditionsByBook = new List<Edition> { edition };

            using var logFactory = new LogFactory();
            var logTarget = new NLog.Targets.MemoryTarget { Layout = "${message}" };
            var logConfig = new NLog.Config.LoggingConfiguration();
            logConfig.AddRuleForAllLevels(logTarget);
            logFactory.Configuration = logConfig;
            var germanShelf = new RootFolder { Id = 2, Path = Path.GetFullPath("/german-audiobooks"), DefaultTags = new() { 2 } };
            var recycle = new Mock<IRecycleBinProvider>();
            var temp = additionalFormat.HasValue ? Directory.CreateTempSubdirectory("shelf-import-") : null;
            using var cleanup = temp == null ? null : new TempDirectoryCleanup(temp);
            string oldPath = null;
            string recycledBytes = null;
            if (temp != null)
            {
                germanShelf.Path = temp.CreateSubdirectory("library").FullName;
                var oldFolder = Path.Combine(germanShelf.Path, "Butcher, Jim", "Storm Front");
                Directory.CreateDirectory(oldFolder);
                oldPath = Path.Combine(oldFolder, "Previous.mp3");
                File.WriteAllText(oldPath, "old audiobook");
                mediaFileService.ExistingFiles.Add(new BookFile
                {
                    Id = 12,
                    EditionId = additionalFormat == true ? edition.Id + 1 : edition.Id,
                    Path = oldPath,
                    MediaType = "audiobook",
                    Quality = new QualityModel(Quality.MP3)
                });
                recycle.Setup(x => x.DeleteFile(It.IsAny<string>(), Path.Combine("Butcher, Jim", "Storm Front")))
                    .Callback<string, string>((path, _) =>
                    {
                        Assert.That(Path.GetDirectoryName(path), Is.EqualTo(oldFolder));
                        recycledBytes = File.ReadAllText(path);
                        File.Delete(path);
                    });
            }
            var englishShelf = new RootFolder { Path = ownRoot };
            var routing = new AudiobookShelfRouting(new[] { germanShelf, englishShelf }, 2, null, null, null);
            var config = Mock.Of<IConfigService>(x => x.AudiobookShelfRoutingMode == mode && x.AllowReplacingAndMovingLibraryFiles);
            var transfer = new Mock<IDiskTransferService>();
            var downloadPath = "/downloads/complete/Storm Front.m4b";
            if (additionalFormat == false)
            {
                downloadPath = Path.Combine(temp.CreateSubdirectory("download").FullName, "Incoming.m4b");
                File.WriteAllText(downloadPath, "replacement audiobook");
                transfer.Setup(x => x.TransferFile(downloadPath, It.IsAny<string>(), TransferMode.Copy, false))
                    .Returns((string source, string target, TransferMode kind, bool _) =>
                    {
                        File.Copy(source, target);
                        return kind;
                    });
            }
            var names = Mock.Of<IBuildFileNames>(x => x.BuildBookFileName(author, edition, It.IsAny<BookFile>(), null) == "Storm Front/Storm Front");
            var roots = Mock.Of<IRootFolderService>();
            var disk = Mock.Of<IDiskProvider>(x => x.FolderExists(It.IsAny<string>()) && x.FileExists(It.IsAny<string>()));
            Mock.Get(disk).Setup(x => x.FolderExists("")).Returns(false);
            if (mode == AudiobookShelfRoutingMode.Enforce && (language == "deu" || additionalFormat.HasValue))
            {
                Mock.Get(disk).Setup(x => x.FolderExists(ownRoot)).Returns(false);
            }
            var realMover = new BookFileMovingService(editionService, Mock.Of<IUpdateBookFileService>(), names,
                new AuthorPathBuilder(names, roots), null, Mock.Of<IEbookColocationPlanner>(x =>
                    x.Plan(It.IsAny<BookFile>(), author, edition, It.IsAny<string>(), null) == new EbookColocationPlan()),
                transfer.Object, disk, null, Mock.Of<IRootFolderWatchingService>(), Mock.Of<IMediaFileAttributeService>(),
                eventAggregator, config, Mock.Of<IFileMutationSafetyService>(), logFactory.GetCurrentClassLogger());

            var router = new Mock<IAudiobookShelfRouter>();
            if (routingFailure)
            {
                router.Setup(x => x.GetRouting()).Throws<System.InvalidOperationException>();
            }
            else
            {
                router.Setup(x => x.GetRouting()).Returns(routing);
            }

            var service = new ImportApprovedBooks(
                mediaFileService,
                metadataTagService,
                mediaInfoExtractor,
                authorService,
                bookService,
                editionService,
                recycle.Object,
                Proxy<IExtraService>(),
                mode == AudiobookShelfRoutingMode.Enforce ? realMover : downloadForced ? mover : Proxy<IMoveBookFiles>(),
                Proxy<IHistoryService>(),
                Proxy<NzbDrone.Core.Download.History.IDownloadHistoryService>(),
                eventAggregator,
                Proxy<IManageCommandQueue>(),
                Proxy<ISeriesBookLinkService>(),
                Proxy<ISeriesService>(),
                Proxy<IQualityProfileService>(),
                Proxy<IM4bConversionService>(),
                logFactory.GetLogger("ImportApprovedBooksNotificationFixture"),
                configService: config,
                customFormatCalculationService: formatCalculationService,
                shelfRouter: router.Object);

            var localBook = new LocalBook
            {
                Path = downloadPath,
                ExistingFile = false,
                IsManualImport = explicitDestination,
                HasManualImportDestination = explicitDestination,
                Book = book,
                Author = author,
                Edition = edition,
                Quality = new QualityModel { Quality = Quality.M4B, Revision = new Revision() },
                RawTags = new RawFileTags
                {
                    AllTags = new Dictionary<string, List<string>>
                    {
                        ["description"] = new() { "A GraphicAudio production" }
                    }
                },
                Part = 1,
                PartCount = 1
            };

            var results = service.Import(
                new List<ImportDecision<LocalBook>> { new(localBook) },
                replaceExisting: additionalFormat != true,
                downloadClientItem: new DownloadClientItem
                {
                    DownloadId = "download-id",
                    DownloadForced = downloadForced,
                    DownloadClientInfo = new DownloadClientItemClientInfo { Name = "qBittorrent", Type = "qbittorrent" }
                },
                importMode: downloadForced ? ImportMode.Move : ImportMode.Copy,
                cancellationToken: CancellationToken.None);

            if (mode == AudiobookShelfRoutingMode.Enforce)
            {
                if (explicitDestination && blankAuthorRoot)
                {
                    Assert.That(localBook.AudiobookShelfRoot, Is.Null);
                    transfer.VerifyNoOtherCalls();
                }

                Assert.That(results.Single().Result, Is.EqualTo(expectedResult), string.Join("; ", results.Single().Errors));
                if (expectedResult == ImportResultType.Rejected)
                {
                    Assert.That(results.Single().Errors, Is.EqualTo(new[] { routingFailure ? "Audiobook shelf undecided: shelf routing unavailable" : "Audiobook shelf undecided: language" }));
                    Assert.That(mediaFileService.AddedFiles, Is.Empty);
                    transfer.VerifyNoOtherCalls();
                }
                else if (expectedResult == ImportResultType.Imported)
                {
                    var expectedRoot = language == "deu" || additionalFormat.HasValue ? germanShelf.Path : author.AudiobookRootFolderPath;
                    var path = Path.Combine(expectedRoot, authorFolder, "Storm Front", "Storm Front.m4b");
                    Assert.That(mediaFileService.AddedFiles.Single().Path, Is.EqualTo(path));
                    if (additionalFormat == false)
                    {
                        transfer.Verify(x => x.TransferFile(downloadPath, It.Is<string>(temporary =>
                            Path.GetDirectoryName(temporary) == Path.GetDirectoryName(path) &&
                            temporary.Contains(".chaptarr-incoming~")), TransferMode.Copy, false), Times.Once);
                        Assert.That(File.ReadAllText(path), Is.EqualTo("replacement audiobook"));
                        Assert.That(File.Exists(downloadPath), Is.False);
                    }
                    else
                    {
                        transfer.Verify(x => x.TransferFile(localBook.Path, path, TransferMode.Move, false), Times.Once);
                    }
                    if (explicitDestination)
                    {
                        Assert.That(logTarget.Logs, Has.Some.EndsWith($"manual destination {ownRoot}"));
                    }

                    if (additionalFormat.HasValue)
                    {
                        Assert.That(logTarget.Logs, Has.Some.Contains("existing-file"));
                        Assert.That(File.Exists(oldPath), Is.EqualTo(additionalFormat.Value));
                        Assert.That(recycledBytes, Is.EqualTo(additionalFormat.Value ? null : "old audiobook"));
                    }
                }

                return;
            }

            Assert.That(results, Has.Count.EqualTo(1));
            Assert.That(results[0].Result, Is.EqualTo(expectedResult));

            if (downloadForced)
            {
                Assert.That(formatCalculationService.LocalBookCalls, Is.EqualTo(0));
                Assert.That(mediaFileService.AddedFiles.Single().Path, Is.EqualTo(mover.DestinationPath));
                Assert.That(logTarget.Logs.Single(line => line.StartsWith("[shelf-routing]")),
                    routingFailure ? Does.Contain("failed") : blankAuthorRoot
                        ? Does.EndWith("decided undecided:audience (de, ?, edition); author root ; undecided")
                        : Does.EndWith($"decided {germanShelf.Path} (de, adult, edition); author root {author.AudiobookRootFolderPath}; MISMATCH"));
                Assert.That(eventAggregator.Events.OfType<BookImportedEvent>(), Has.Exactly(1).Items);
            }
            else
            {
                Assert.That(results[0].Errors.Single(), Does.Contain("matched No Audio Plays custom format on file tags"));
                Assert.That(formatCalculationService.LocalBookCalls, Is.EqualTo(1));
                Assert.That(mediaFileService.AddedFiles, Is.Empty);
                Assert.That(logTarget.Logs, Has.None.StartsWith("[shelf-routing]"));
                Assert.That(eventAggregator.Events.OfType<BookImportedEvent>(), Is.Empty);
            }
        }
    }
}
