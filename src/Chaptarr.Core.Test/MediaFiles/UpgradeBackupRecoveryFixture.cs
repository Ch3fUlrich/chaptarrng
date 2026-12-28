using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Books;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;
using NzbDrone.Core.Messaging.Commands;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.ProgressMessaging;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class UpgradeBackupRecoveryFixture
    {
        [TestCase(false)]
        [TestCase(true)]
        public void scan_restores_an_interrupted_upgrade_before_it_enumerates_media(bool occupied)
        {
            var temp = Directory.CreateTempSubdirectory("example-upgrade-");
            var original = Path.Combine(temp.FullName, "Example Part.m4b");
            var backup = ImportApprovedBooks.GetUniqueUpgradeBackupPath(original);
            File.WriteAllText(backup, "old bytes");
            if (occupied)
            {
                File.WriteAllText(original, "new bytes");
            }

            var previous = ProgressMessageContext.CommandModel;
            ProgressMessageContext.CommandModel = new CommandModel { Id = 42, Status = CommandStatus.Started };
            try
            {
                var root = new RootFolder { Path = temp.FullName };
                var disks = Mock.Of<IDiskProvider>(x => x.FolderExists(root.Path) && x.GetFiles(root.Path, true) == new[] { backup });
                var roots = Mock.Of<IRootFolderService>(x => x.GetBestRootFolder(root.Path) == root);
                var orchestrator = new Mock<IImportOrchestrator>();
                string contentsDuringScan = null;
                orchestrator.Setup(x => x.ProcessFilesAsync(root.Path, root, 42, null, FilterFilesType.Known))
                    .Callback(() => contentsDuringScan = File.Exists(original) ? File.ReadAllText(original) : null)
                    .ReturnsAsync(new OrchestratorImportResult { CleanupSafe = true, ScannedFilePaths = new() { original } });
                var media = Mock.Of<IMediaFileService>(x =>
                    x.GetFileWithPath(It.IsAny<List<string>>()) == new List<BookFile> { new() { Id = 9, Path = original } });
                var commands = Mock.Of<IManageCommandQueue>(x => x.Get(42) == ProgressMessageContext.CommandModel);
                var service = new DiskScanService(Mock.Of<IConfigService>(), disks, null, null,
                    media, null, null, orchestrator.Object, Mock.Of<IAuthorService>(x => x.GetAuthors(It.IsAny<List<int>>()) == new List<Author>()),
                    roots, Mock.Of<IMediaFileTableCleanupService>(),
                    commands, Mock.Of<IEventAggregator>(), LogManager.GetCurrentClassLogger());

                service.ScanRootFolder(root.Path, cancellationToken: CancellationToken.None);

                Assert.That(contentsDuringScan, Is.EqualTo(occupied ? "new bytes" : "old bytes"));
                Assert.That(File.Exists(backup), Is.EqualTo(occupied));
            }
            finally
            {
                ProgressMessageContext.CommandModel = previous;
                temp.Delete(recursive: true);
            }
        }

        [Test]
        public void a_long_backup_name_restores_to_the_complete_original_name()
        {
            var temp = Directory.CreateTempSubdirectory("example-upgrade-");
            var original = Path.Combine(temp.FullName, new string('a', 251) + ".m4b");
            try
            {
                File.WriteAllText(original, "old bytes");
                var backup = UpgradeBackupRecovery.Stage(original);
                UpgradeBackupRecovery.Finish(original, backup);

                Assert.That(UpgradeBackupRecovery.RestoreBeforeScan(temp.FullName, LogManager.GetCurrentClassLogger()), Is.True);
                Assert.That(File.ReadAllText(original), Is.EqualTo("old bytes"));
                Assert.That(Directory.GetFiles(temp.FullName), Is.EqualTo(new[] { original }));
            }
            finally
            {
                temp.Delete(recursive: true);
            }
        }

        [TestCase(false)]
        [TestCase(true)]
        public void recycle_bin_uses_original_name_with_suffix_only_on_collision(bool occupied)
        {
            var root = Path.GetFullPath("Example Shelf");
            var bin = Path.GetFullPath("Example Recycle");
            var backup = ImportApprovedBooks.GetUniqueUpgradeBackupPath(Path.Combine(root, "Example Part.m4b"));
            var originalDestination = Path.Combine(bin, "Example Part.m4b");
            var disk = Mock.Of<IDiskProvider>(x => x.FileExists(originalDestination) == occupied);
            var config = Mock.Of<IConfigService>(x => x.RecycleBin == bin);
            var transfer = new Mock<IDiskTransferService>();
            var service = new RecycleBinProvider(transfer.Object, disk, config, LogManager.GetCurrentClassLogger());

            service.DeleteFile(backup);

            var destination = occupied ? Path.Combine(bin, "Example Part_2.m4b") : originalDestination;
            transfer.Verify(x => x.TransferFile(backup, destination, TransferMode.Move, false), Times.Once);
        }
    }
}
