using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.CustomFormats;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Extras;
using NzbDrone.Core.History;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Parser.Model;
using NzbDrone.Core.Profiles.Qualities;
using NzbDrone.Core.Qualities;

namespace Chaptarr.Core.Test.MediaFiles
{
    public partial class ImportApprovedBooksAdditionalCopyFixture
    {
        private sealed class DuplicateImportOutcome
        {
            public List<ImportResult> Results { get; init; }
            public StubMediaFileService MediaFileService { get; init; }
            public StubRecycleBinProvider RecycleBin { get; init; }
            public string DestinationPath { get; init; }
            public bool ExistingFilesOnDisk { get; init; }
            public bool SourceFilesOnDisk { get; init; }
            public int StagedFiles { get; init; }
            public int TransferCalls { get; init; }
            public string DestinationContent { get; init; }
            public string ReplicaContent { get; init; }
            public int DestinationFileExistsProbes { get; init; }
        }

        private static string ExtensionForQuality(Quality quality)
        {
            if (quality == Quality.M4B)
            {
                return ".m4b";
            }

            if (quality == Quality.MP3)
            {
                return ".mp3";
            }

            return quality == Quality.MOBI ? ".mobi" : ".epub";
        }

        private static DuplicateImportOutcome RunDuplicateImportScenario(
            Quality existingQuality,
            Quality incomingQuality,
            int fileCount = 1,
            bool isManualImport = false,
            Revision incomingRevision = null,
            bool upgradeAllowed = true,
            ICustomFormatCalculationService customFormats = null,
            int? existingFileCount = null,
            bool existingAtDestination = false,
            bool existingUnmappedAtSource = false,
            int? existingEditionIdOverride = null,
            DateTime? existingLastRemoteSearchTime = null,
            bool existingUntracked = false,
            bool destinationFolderMissing = false,
            bool replaceExisting = true,
            bool downloadForced = false,
            bool keepExistingLibraryFileOnImportConflict = false,
            bool bookshelfMatchCompatibility = false,
            bool isGeneratedConversion = false,
            string existingContent = "existing",
            string incomingContent = "incoming", bool blockSecondDestination = false, bool blockFirstDestination = false,
            int failUpgradeTransferAt = 0, string incompletePart = null, bool withReplica = false, bool retryInterrupted = false, bool sameUpgradeNames = false, bool keepFirstPart = false, bool relocateTracked = false, bool calibreUpgrade = false, long? batchFreeSpace = null, bool failCopyCommit = false, bool convertNewBook = false, bool allowLibraryChanges = true, bool restartNew = false, ImportMode mode = ImportMode.Copy, bool missingRow = false, bool retagFirstPart = false)
        {
            var tempDir = Path.Combine(TestContext.CurrentContext.WorkDirectory, $"duplicate-import-{Guid.NewGuid():N}");
            var libraryDir = Path.Combine(tempDir, "library");
            var incomingDir = Path.Combine(tempDir, "incoming");
            Directory.CreateDirectory(libraryDir);
            Directory.CreateDirectory(incomingDir);

            try
            {
                var audiobookProfile = new QualityProfile
                {
                    Id = 901,
                    Name = "Audiobooks",
                    ProfileType = ProfileType.Audiobook,
                    UpgradeAllowed = upgradeAllowed,
                    ConvertToQualityId = convertNewBook ? Quality.M4B.Id : null,
                    Items = new List<QualityProfileQualityItem>
                    {
                        new() { Allowed = true, Quality = Quality.MP3 },
                        new() { Allowed = true, Quality = Quality.M4B }
                    }
                };

                var ebookProfile = new QualityProfile
                {
                    Id = 902,
                    Name = "Ebooks",
                    ProfileType = ProfileType.Ebook,
                    UpgradeAllowed = upgradeAllowed,
                    Items = new List<QualityProfileQualityItem>
                    {
                        new() { Allowed = true, Quality = Quality.EPUB },
                        new() { Allowed = true, Quality = Quality.MOBI }
                    }
                };

                var isEbook = BookFile.DetermineMediaType(new QualityModel { Quality = incomingQuality }) == "ebook";

                var author = new Author
                {
                    Id = 910,
                    Name = "Christopher Rice",
                    AudiobookRootFolderPath = Path.Combine(libraryDir, "audiobooks"),
                    AudiobookPath = Path.Combine(libraryDir, "audiobooks", "Christopher Rice"),
                    AudiobookQualityProfileId = audiobookProfile.Id,
                    AudiobookQualityProfile = audiobookProfile,
                    EbookRootFolderPath = Path.Combine(libraryDir, "ebooks"),
                    EbookPath = Path.Combine(libraryDir, "ebooks", "Christopher Rice"),
                    EbookQualityProfileId = ebookProfile.Id,
                    EbookQualityProfile = ebookProfile
                };

                var book = new Book
                {
                    Id = 920,
                    Title = "The Vines",
                    TitleSlug = "the-vines",
                    CleanTitle = "thevines",
                    MediaType = isEbook ? BookMediaType.Ebook : BookMediaType.Audiobook,
                    AnyEditionOk = true,
                    Author = author,
                    AuthorId = author.Id
                };

                var edition = new Edition
                {
                    Id = 930,
                    BookId = book.Id,
                    Book = book,
                    Title = "The Vines",
                    Format = isEbook ? "ebook" : "audiobook",
                    IsEbook = isEbook,
                    ReadingFormatId = isEbook ? 3 : 2,
                    Monitored = true
                };

                book.Editions = new List<Edition> { edition };

                var destinationPath = destinationFolderMissing
                    ? Path.Combine(libraryDir, "new-book-folder", $"imported{ExtensionForQuality(incomingQuality)}")
                    : Path.Combine(libraryDir, $"imported{ExtensionForQuality(incomingQuality)}");

                var otherEdition = existingEditionIdOverride.HasValue
                    ? new Edition
                    {
                        Id = existingEditionIdOverride.Value,
                        BookId = book.Id,
                        Book = book,
                        Title = "The Vines (other edition)",
                        Format = isEbook ? "ebook" : "audiobook",
                        IsEbook = isEbook,
                        ReadingFormatId = isEbook ? 3 : 2,
                        Monitored = true
                    }
                    : null;

                var replicaPath = Path.Combine(libraryDir, "Replica", "Example.epub");
                if (withReplica)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(replicaPath));
                    File.WriteAllText(replicaPath, existingContent);
                }

                var mediaFileService = new StubMediaFileService
                {
                    AllowUpdates = existingAtDestination || existingUnmappedAtSource || sameUpgradeNames || keepFirstPart || relocateTracked,
                    ThrowOnReplace = failCopyCommit
                };
                var existingPaths = new List<string>();
                for (var i = 0; i < (existingFileCount ?? fileCount); i++)
                {
                    var existingPath = existingAtDestination && i == 0
                        ? destinationPath
                        : sameUpgradeNames && retryInterrupted
                            ? Path.Combine(libraryDir, $"imported-part-{i + 1}{ExtensionForQuality(incomingQuality)}")
                            : Path.Combine(libraryDir, $"The Vines - Part {i + 1}{ExtensionForQuality(existingQuality)}");
                    File.WriteAllText(existingPath, existingContent);
                    existingPaths.Add(existingPath);

                    if (existingUntracked && (!existingAtDestination || i == 0))
                    {
                        continue;
                    }

                    var existingFile = new BookFile
                    {
                        Id = 9001 + i,
                        CalibreId = calibreUpgrade ? 83 : 0,
                        Path = existingPath,
                        EditionId = otherEdition?.Id ?? edition.Id,
                        Edition = otherEdition ?? edition,
                        ReplicaPaths = withReplica ? new List<string> { replicaPath } : null,
                        Size = new FileInfo(existingPath).Length,
                        Part = i + 1,
                        PartCount = fileCount,
                        LastRemoteSearchTime = existingLastRemoteSearchTime,
                        Quality = new QualityModel { Quality = existingQuality, Revision = new Revision() }
                    };

                    mediaFileService.FilesByBook.Add(existingFile);
                    mediaFileService.FilesByPath[existingPath] = existingFile;
                }

                if (missingRow)
                {
                    File.Delete(existingPaths.Single());
                    File.WriteAllText(Path.Combine(libraryDir, "shelf-mounted"), string.Empty);
                }

                var sourcePaths = new List<string>();
                var decisions = new List<ImportDecision<LocalBook>>();
                for (var i = 0; i < fileCount; i++)
                {
                    var keepPart = keepFirstPart && i == 0;
                    var sourcePath = relocateTracked ? existingPaths[i] : keepPart ? existingPaths[0] : Path.Combine(incomingDir, $"part-{i + 1}{ExtensionForQuality(incomingQuality)}");
                    if (!keepPart && !relocateTracked)
                    {
                        File.WriteAllText(sourcePath, incomingContent);
                    }

                    sourcePaths.Add(sourcePath);
                    if (existingUnmappedAtSource && i == 0)
                    {
                        mediaFileService.Add(new BookFile
                        {
                            Path = sourcePath,
                            EditionId = 0,
                            Part = 1,
                            PartCount = fileCount,
                            Size = new FileInfo(sourcePath).Length,
                            Modified = File.GetLastWriteTimeUtc(sourcePath),
                            LastRemoteSearchTime = existingLastRemoteSearchTime,
                            Quality = new QualityModel { Quality = incomingQuality, Revision = new Revision() }
                        });
                    }

                    decisions.Add(new ImportDecision<LocalBook>(new LocalBook
                    {
                        Path = sourcePath,
                        Book = book,
                        Author = author,
                        Edition = edition,
                        Part = i + 1,
                        PartCount = fileCount,
                        Quality = new QualityModel { Quality = incomingQuality, Revision = incomingRevision ?? new Revision() },
                        IsManualImport = isManualImport,
                        ExistingFile = existingUnmappedAtSource || keepPart,
                        HasManualImportDestination = relocateTracked,
                        ManualImportFolder = relocateTracked ? libraryDir : null,
                        IsGeneratedConversion = isGeneratedConversion,
                        Size = new FileInfo(sourcePath).Length,
                        Modified = File.GetLastWriteTimeUtc(sourcePath)
                    }));
                }

                if (incompletePart == "unmatched")
                {
                    decisions[1].Item.Book = null;
                }
                else if (incompletePart == "rejected-unmatched")
                {
                    decisions[1].Item.Book = null;
                    decisions[1].Reject(new Rejection("example unmatched audio part"));
                }
                else if (incompletePart == "image")
                {
                    decisions[1].Item.Book = null;
                    decisions[1].Item.Path = Path.ChangeExtension(decisions[1].Item.Path, ".jpg");
                }
                else if (incompletePart == "rejected")
                {
                    decisions[1].Reject(new Rejection("example rejected part"));
                }

                var recycleBin = new StubRecycleBinProvider();
                var (bookService, bookProxy) = CreateBookService(new List<Book> { book });
                var mover = new StubMoveBookFiles
                {
                    DestinationPath = destinationPath,
                    TransferFilesOnDisk = true,
                    FailUpgradeTransferAt = failUpgradeTransferAt,
                    UpgradeReplicaPaths = withReplica ? new List<string> { replicaPath } : null
                };
                if (fileCount > 1)
                {
                    // Each part of a multi-file set has its own destination; a shared one would make every part after the
                    // first look like an occupied destination now that occupied destinations are rejected.
                    for (var i = 0; i < sourcePaths.Count; i++)
                    {
                        mover.DestinationsBySource[sourcePaths[i]] = Path.Combine(libraryDir, $"imported-part-{i + 1}{ExtensionForQuality(incomingQuality)}");
                        BlockUpgradeTestDestination((blockSecondDestination && i == 1) || (blockFirstDestination && i == 0), mover.DestinationsBySource[sourcePaths[i]]);
                    }
                }
                var duplicateScenarioDisk = DispatchProxy.Create<IDiskProvider, DiskProviderProxy>();
                var diskProxy = (DiskProviderProxy)(object)duplicateScenarioDisk;

                diskProxy.AvailableSpace = batchFreeSpace ?? long.MaxValue;

                if (retryInterrupted)
                {
                    LeavePendingUpgrade(libraryDir, mediaFileService, existingPaths, sourcePaths, mover);
                }

                ImportApprovedBooks CreateImporter() => new ImportApprovedBooks(
                    mediaFileService,
                    new StubMetadataTagService(),
                    new StubMediaInfoExtractor(),
                    Proxy<IAuthorService>(),
                    bookService,
                    CreateEditionService(new List<Edition> { edition }),
                    recycleBin,
                    Proxy<IExtraService>(),
                    mover,
                    Proxy<IHistoryService>(),
                    Proxy<NzbDrone.Core.Download.History.IDownloadHistoryService>(),
                    new NoOpEventAggregator(),
                    Proxy<IManageCommandQueue>(),
                    Proxy<ISeriesBookLinkService>(),
                    Proxy<ISeriesService>(),
                    Proxy<IQualityProfileService>(),
                    Proxy<IM4bConversionService>(),
                    LogManager.GetLogger("ImportApprovedBooksAdditionalCopyFixture"),
                    diskProvider: duplicateScenarioDisk,
                    configService: CreateConfigService(
                        keepExistingLibraryFileOnImportConflict: keepExistingLibraryFileOnImportConflict,
                        bookshelfMatchCompatibility: bookshelfMatchCompatibility, allowLibraryChanges: allowLibraryChanges),
                    customFormatCalculationService: customFormats,
                    rootFolderService: retryInterrupted || calibreUpgrade || missingRow ? ExampleImportRoot(libraryDir, calibreUpgrade) : null,
                    calibre: calibreUpgrade ? ExampleCalibre(destinationPath) : null);

                var service = CreateImporter();
                if (failCopyCommit)
                {
                    Assert.Throws<InvalidOperationException>(() => service.Import(decisions, replaceExisting: true,
                        downloadClientItem: new DownloadClientItem { DownloadId = "example-copy" }, importMode: ImportMode.Copy));
                    Assert.That(bookProxy.InsertedBooks, Has.Count.EqualTo(1));
                    Assert.That(bookProxy.DeletedBookIds, Is.EquivalentTo(bookProxy.InsertedBooks.Select(copy => copy.Id)));
                    return null;
                }

                var results = ImportWithOptionalRestart(service, CreateImporter, decisions, replaceExisting, downloadForced,
                    retryInterrupted ? ImportMode.Move : mode, restartNew, mediaFileService, sourcePaths, retagFirstPart);

                if (retryInterrupted)
                {
                    AssertRetryScan(libraryDir, mediaFileService);
                }

                return new DuplicateImportOutcome
                {
                    Results = results,
                    MediaFileService = mediaFileService,
                    RecycleBin = recycleBin,
                    DestinationPath = destinationPath,
                    ExistingFilesOnDisk = existingPaths.All(File.Exists),
                    SourceFilesOnDisk = sourcePaths.All(File.Exists),
                    TransferCalls = mover.CopyCalls + mover.MoveCalls,
                    StagedFiles = mover.StagedFiles,
                    ReplicaContent = File.Exists(replicaPath) ? File.ReadAllText(replicaPath) : null,
                    DestinationContent = File.Exists(destinationPath) ? File.ReadAllText(destinationPath) : null,
                    DestinationFileExistsProbes = diskProxy.FileExistsCalls.Count(call => call == destinationPath)
                };
            }
            finally
            {
                if (Directory.Exists(tempDir))
                {
                    Directory.Delete(tempDir, recursive: true);
                }
            }
        }
    }
}
