using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class UpgradeBackupRecoveryFixture
    {
        [Test]
        public void a_backup_without_a_journal_is_reported_and_left_in_place()
        {
            var temp = Directory.CreateTempSubdirectory("example-upgrade-");
            var original = Path.Combine(temp.FullName, "Example Part.m4b");
            var backup = ImportApprovedBooks.GetUniqueUpgradeBackupPath(original);
            File.WriteAllText(backup, "old bytes");
            try
            {
                var disk = Mock.Of<IDiskProvider>(x => x.GetFiles(temp.FullName, false) == new[] { backup });
                var skipped = new HashSet<string>();
                var walker = new UpgradeScanWalker(disk, null, null, LogManager.GetCurrentClassLogger());

                _ = walker.Enumerate(temp.FullName, temp.FullName, skipped).ToArray();

                Assert.That(skipped, Does.Contain(temp.FullName));
                Assert.That(File.ReadAllText(backup), Is.EqualTo("old bytes"));
                Assert.That(File.Exists(original), Is.False);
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
