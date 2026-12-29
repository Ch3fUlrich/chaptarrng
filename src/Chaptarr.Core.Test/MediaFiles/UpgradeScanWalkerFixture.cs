using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.MediaFiles.BookImport;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class UpgradeScanWalkerFixture
    {
        private static readonly Logger Logger = LogManager.GetCurrentClassLogger();

        [Test]
        public void skipped_folders_protect_their_rows_while_another_book_recovers_and_cleanup_continues()
        {
            var root = Directory.CreateTempSubdirectory("example-scan-");
            try
            {
                var foreign = Directory.CreateDirectory(Path.Combine(root.FullName, "lost+found")).FullName;
                var unreadable = Directory.CreateDirectory(Path.Combine(root.FullName, "Hidden Book")).FullName;
                var book = Directory.CreateDirectory(Path.Combine(root.FullName, "Restored Book")).FullName;
                var source = Path.Combine(root.FullName, "incoming.tmp");
                File.WriteAllText(source, "new bytes");
                var old = UpgradeJournal.OldFile.Create(Path.Combine(book, "Old.m4b"), "");
                File.WriteAllText(old.Original, "old bytes");
                var incoming = UpgradeJournal.IncomingFile.Create(source, Path.Combine(book, "New.m4b"), removeSource: false);

                using (var journal = UpgradeJournal.Prepare(new[] { incoming }, new[] { old }))
                {
                    File.Copy(source, incoming.Temporary);
                    journal.Seal();
                    journal.Swap();
                }

                var disk = new Mock<IDiskProvider>();
                disk.Setup(x => x.GetFiles(It.IsAny<string>(), false)).Returns((string folder, bool _) =>
                    folder == unreadable ? Denied() : Directory.EnumerateFiles(folder));
                disk.Setup(x => x.GetDirectories(It.IsAny<string>())).Returns((string folder) => Directory.EnumerateDirectories(folder));
                var walker = new UpgradeScanWalker(disk.Object, null, null, Logger);
                var skipped = new HashSet<string>();

                var found = walker.Enumerate(root.FullName, root.FullName, skipped).ToList();

                Assert.That(found, Does.Contain(old.Original));
                Assert.That(found, Does.Not.Contain(incoming.Final));
                Assert.That(skipped, Is.EquivalentTo(new[] { unreadable, foreign }));
                disk.Verify(x => x.GetFiles(unreadable, false), Times.Once);
                disk.Verify(x => x.GetFiles(foreign, false), Times.Never);
                disk.Verify(x => x.GetFiles(book, false), Times.Once);

                var inaccessible = new BookFile { Id = 1, Path = Path.Combine(unreadable, "Tracked.m4b") };
                var external = new BookFile { Id = 2, Path = Path.Combine(foreign, "Other.m4b") };
                var actuallyMissing = new BookFile { Id = 3, Path = Path.Combine(book, "Missing.m4b") };
                var media = new Mock<IMediaFileService>();
                media.Setup(x => x.GetFilesWithBasePath(root.FullName, null)).Returns(new List<BookFile> { inaccessible, external, actuallyMissing });

                new MediaFileTableCleanupService(media.Object, disk.Object, Logger).Clean(root.FullName, found, null, skipped);

                media.Verify(x => x.DeleteMany(It.Is<List<BookFile>>(files => files.SequenceEqual(new[] { actuallyMissing })),
                    DeleteMediaFileReason.MissingFromDisk), Times.Once);
            }
            finally
            {
                root.Delete(recursive: true);
            }
        }

        private static IEnumerable<string> Denied()
        {
            yield return "example-lazy-entry";
            throw new UnauthorizedAccessException("example unreadable folder");
        }
    }
}
