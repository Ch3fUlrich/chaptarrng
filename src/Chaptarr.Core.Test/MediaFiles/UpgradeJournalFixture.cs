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
        public void cross_shelf_replacement_stores_the_journal_only_on_the_receiving_shelf()
        {
            using var library = new TemporaryLibrary();
            var originalRoot = library.Directory.CreateSubdirectory("Original").FullName;
            var receivingRoot = library.Directory.CreateSubdirectory("Receiving").FullName;
            var original = library.Original(Path.Combine(originalRoot, "Original.m4b"));
            var incoming = library.Stage(Path.Combine(receivingRoot, "New.m4b"));
            var roots = new[] { originalRoot, receivingRoot };
            string journalPath;
            using (var journal = UpgradeJournal.PrepareAtRoot(new[] { incoming }, new[] { original }, receivingRoot, roots))
            {
                journalPath = journal.Path;
                Assert.That(Path.GetRelativePath(receivingRoot, journalPath), Does.StartWith(".chaptarr-upgrades/"));
                Assert.That(Directory.GetFiles(library.Directory.FullName), Is.Empty);
                journal.Seal();
                journal.Swap();
            }

            Assert.That(UpgradeJournal.Recover(journalPath, _ => false, _ => { }, null, Logger, libraryRoots: roots), Is.True);
            Assert.That(File.ReadAllText(original.Original), Is.EqualTo("original"));
            Assert.That(File.Exists(incoming.Final), Is.False);
        }

        [TestCase(false)]
        [TestCase(true)]
        public void restart_leaves_a_persons_file_and_every_other_part_in_place(bool upgrade)
        {
            using var library = new TemporaryLibrary();
            var incoming = new[] { library.Stage("First.m4b"), library.Stage("Second.m4b") };
            var old = upgrade ? new[] { library.Original("First.m4b"), library.Original("Second.m4b") } :
                Array.Empty<UpgradeJournal.OldFile>();
            string path;
            using (var journal = UpgradeJournal.Prepare(incoming, old))
            {
                path = journal.Path;
                journal.Seal();
                journal.Swap();
            }

            var replacement = Path.Combine(library.Directory.FullName, "Personal");
            File.WriteAllText(replacement, "personal");
            File.Move(replacement, incoming[1].Final, overwrite: true);

            Assert.That(UpgradeJournal.Recover(path, _ => false, _ => { }, null, Logger), Is.False);
            Assert.That(File.ReadAllText(incoming[0].Final), Is.EqualTo("incoming"));
            Assert.That(File.ReadAllText(incoming[1].Final), Is.EqualTo("personal"));
            Assert.That(old.All(file => File.ReadAllText(file.Backup) == "original"), Is.True);
        }

        [Test]
        public void restart_keeps_a_file_registered_after_the_swap()
        {
            using var library = new TemporaryLibrary();
            var file = library.Stage("Tracked.m4b");
            string path;
            using (var journal = UpgradeJournal.Prepare(new[] { file }, Array.Empty<UpgradeJournal.OldFile>()))
            {
                path = journal.Path;
                journal.Seal();
                journal.Swap();
            }

            var tracked = new BookFile { Id = 51, Path = file.Final, Size = file.Size };
            Assert.That(UpgradeJournal.Recover(path, _ => false, _ => { }, null, Logger,
                getTrackedFile: candidate => candidate == tracked.Path ? tracked : null), Is.False);
            Assert.That(File.ReadAllText(file.Final), Is.EqualTo("incoming"));
        }

        private sealed class TemporaryLibrary : IDisposable
        {
            public DirectoryInfo Directory { get; } = System.IO.Directory.CreateTempSubdirectory("example-recovery-");

            public UpgradeJournal.IncomingFile Stage(string name)
            {
                var final = Path.Combine(Directory.FullName, name);
                var source = final + ".download";
                File.WriteAllText(source, "incoming");
                var file = UpgradeJournal.IncomingFile.Create(source, final, removeSource: true);
                File.Copy(source, file.Temporary);
                return file;
            }

            public UpgradeJournal.OldFile Original(string name)
            {
                var path = Path.Combine(Directory.FullName, name);
                File.WriteAllText(path, "original");
                return UpgradeJournal.OldFile.Create(path, "");
            }

            public void Dispose() => Directory.Delete(recursive: true);
        }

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

                var hasCommittedBackups = stoppedAfter == 4 || (stoppedAfter == 5 && partCount > 1);
                var retained = stoppedAfter == 1 || hasCommittedBackups;
                Assert.That(UpgradeJournal.Recover(journalPath, _ => stoppedAfter >= 4, _ => { }, recycler.Object, Logger), Is.EqualTo(!retained));
                Assert.That(File.Exists(journalPath), Is.EqualTo(retained));
                Assert.That(old.Any(file => File.Exists(file.Backup)), Is.EqualTo(hasCommittedBackups));
                Assert.That(incoming.All(file => File.Exists(file.Temporary)), Is.EqualTo(stoppedAfter == 1));
                if (stoppedAfter < 4)
                {
                    Assert.That(old.Select(file => File.ReadAllText(file.Original)), Is.All.EqualTo("original"));
                    Assert.That(incoming.All(file => File.Exists(file.Source)), Is.True);
                    Assert.That(sameNames || incoming.All(file => !File.Exists(file.Final)), Is.True);
                }
                else
                {
                    Assert.That(incoming.Select(file => File.ReadAllText(file.Final)), Is.All.EqualTo("incoming"));
                    Assert.That(incoming.All(file => File.Exists(file.Source)), Is.True);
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
        public void recovery_preserves_backups_and_a_changed_download_path(bool committed)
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
                Assert.That(recovered, Is.False);
                Assert.That(File.ReadAllText(original), Is.EqualTo("new bytes"));
                Assert.That(File.Exists(old.Backup), Is.True);
                Assert.That(File.ReadAllText(source), Is.EqualTo("a different download with the same name"));

                if (committed)
                {
                    File.Move(old.Backup, Path.Combine(root.FullName, "Reviewed.m4b"));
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
