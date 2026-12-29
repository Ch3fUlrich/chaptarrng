using System;
using System.IO;
using System.Linq;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.MediaFiles;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    public class UpgradeJournalFixture
    {
        private static readonly Logger Logger = LogManager.GetCurrentClassLogger();

        [Test]
        public void restart_recovers_each_upgrade_step(
            [Values(1, 2, 3, 4, 5)] int stoppedAfter,
            [Values(1, 3)] int partCount,
            [Values(false, true)] bool sameNames)
        {
            var folder = Directory.CreateTempSubdirectory("example-journal-");
            try
            {
                var library = Directory.CreateDirectory(Path.Combine(folder.FullName, "Book")).FullName;
                var download = Directory.CreateDirectory(Path.Combine(folder.FullName, "Download")).FullName;
                var old = Enumerable.Range(1, partCount)
                    .Select(part => UpgradeJournal.OldFile.Create(Path.Combine(library, $"Old {part}.mp3"), "")).ToArray();
                var incoming = Enumerable.Range(1, partCount)
                    .Select(part =>
                    {
                        var source = Path.Combine(download, $"Part {part}.m4b");
                        File.WriteAllText(source, "incoming");
                        return UpgradeJournal.IncomingFile.Create(source,
                            sameNames ? old[part - 1].Original : Path.Combine(library, $"New {part}.m4b"),
                            removeSource: part == 1);
                    }).ToArray();
                foreach (var file in old)
                {
                    File.WriteAllText(file.Original, "original");
                }

                var recycler = new Mock<IRecycleBinProvider>();
                recycler.Setup(bin => bin.DeleteFile(It.IsAny<string>(), ""))
                    .Callback((string file, string _) => File.Delete(file));
                string journalPath;
                using (var journal = UpgradeJournal.Prepare(incoming, old))
                {
                    journalPath = journal.Path;
                    foreach (var file in incoming)
                    {
                        File.Copy(file.Source, file.Temporary);
                    }

                    if (stoppedAfter >= 2)
                    {
                        journal.Seal();
                    }

                    if (stoppedAfter >= 3)
                    {
                        journal.Swap();
                    }

                    // At step 4 the database transaction committed but the journal flag may not have.
                    if (stoppedAfter == 5)
                    {
                        journal.MarkCommitted();
                        recycler.Object.DeleteFile(old[0].Backup);
                    }
                }

                Assert.That(UpgradeJournal.Recover(journalPath, _ => stoppedAfter >= 4, _ => { }, recycler.Object, Logger), Is.True);
                Assert.That(File.Exists(journalPath), Is.False);
                Assert.That(old.All(file => !File.Exists(file.Backup)), Is.True);
                Assert.That(incoming.All(file => !File.Exists(file.Temporary)), Is.True);
                if (stoppedAfter < 4)
                {
                    Assert.That(old.Select(file => File.ReadAllText(file.Original)), Is.All.EqualTo("original"));
                    Assert.That(incoming.All(file => File.Exists(file.Source)), Is.True);
                    Assert.That(sameNames || incoming.All(file => !File.Exists(file.Final)), Is.True);
                }
                else
                {
                    Assert.That(incoming.Select(file => File.ReadAllText(file.Final)), Is.All.EqualTo("incoming"));
                    Assert.That(incoming.Where(file => File.Exists(file.Source)), Is.EquivalentTo(incoming.Skip(1)));
                    Assert.That(sameNames || old.All(file => !File.Exists(file.Original)), Is.True);
                }
            }
            finally
            {
                folder.Delete(recursive: true);
            }
        }
        [Test]
        [Platform("Linux")]
        public void a_scan_through_a_symlink_cannot_recover_a_running_upgrade()
        {
            var root = Directory.CreateTempSubdirectory("example-alias-");
            try
            {
                var library = Directory.CreateDirectory(Path.Combine(root.FullName, "Library")).FullName;
                var alias = Path.Combine(root.FullName, "Alias");
                Directory.CreateSymbolicLink(alias, library);
                var original = Path.Combine(library, "Old.m4b");
                var source = Path.Combine(root.FullName, "Download.m4b");
                File.WriteAllText(original, "old bytes");
                File.WriteAllText(source, "new bytes");
                var old = UpgradeJournal.OldFile.Create(original, "");
                var incoming = UpgradeJournal.IncomingFile.Create(source, original, removeSource: true);

                using var journal = UpgradeJournal.Prepare(new[] { incoming }, new[] { old });
                File.Copy(source, incoming.Temporary);
                journal.Seal();
                journal.Swap();
                var aliasJournal = Path.Combine(alias, "..", "Alias", Path.GetFileName(journal.Path));

                Assert.That(UpgradeJournal.IsActive(Path.Combine(alias, "Old.m4b")), Is.True);
                Assert.That(UpgradeJournal.Recover(aliasJournal, _ => false, _ => { }, null, Logger), Is.False);
                Assert.That(File.ReadAllText(original), Is.EqualTo("new bytes"));
                Assert.That(File.ReadAllText(old.Backup), Is.EqualTo("old bytes"));
            }
            finally
            {
                root.Delete(recursive: true);
            }
        }

        [TestCase(false)]
        [TestCase(true)]
        public void recycle_failure_is_retried_and_rollback_does_not_touch_an_occupied_download_path(bool committed)
        {
            var root = Directory.CreateTempSubdirectory("example-journal-conflict-");
            try
            {
                var library = Directory.CreateDirectory(Path.Combine(root.FullName, "Library")).FullName;
                var source = Path.Combine(root.FullName, "Download.m4b");
                var original = Path.Combine(library, "Old.m4b");
                File.WriteAllText(source, "new bytes");
                File.WriteAllText(original, "old bytes");
                var old = UpgradeJournal.OldFile.Create(original, "");
                var incoming = UpgradeJournal.IncomingFile.Create(source, original, removeSource: true);
                var bin = new Mock<IRecycleBinProvider>();
                bin.Setup(x => x.DeleteFile(old.Backup, "")).Throws(new IOException("example unavailable recycle bin"));

                string path;
                using (var journal = UpgradeJournal.Prepare(new[] { incoming }, new[] { old }))
                {
                    path = journal.Path;
                    File.Copy(source, incoming.Temporary);
                    journal.Seal();
                    journal.Swap();
                    File.WriteAllText(source, "a different download with the same name");
                }

                var recovered = UpgradeJournal.Recover(path, _ => committed, _ => { }, bin.Object, Logger);
                Assert.That(recovered, Is.EqualTo(!committed));
                Assert.That(File.ReadAllText(original), Is.EqualTo(committed ? "new bytes" : "old bytes"));
                Assert.That(File.Exists(old.Backup), Is.EqualTo(committed));
                Assert.That(File.ReadAllText(source), Is.EqualTo("a different download with the same name"));

                if (committed)
                {
                    bin.Setup(x => x.DeleteFile(old.Backup, "")).Callback(() => File.Delete(old.Backup));
                    Assert.That(UpgradeJournal.Recover(path, _ => true, _ => { }, bin.Object, Logger), Is.True);
                    Assert.That(File.ReadAllText(original), Is.EqualTo("new bytes"));
                }
            }
            finally
            {
                root.Delete(recursive: true);
            }
        }
    }
}
