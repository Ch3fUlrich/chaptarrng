using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Abstractions;
using System.Linq;
using Moq;
using NLog;
using NLog.Config;
using NLog.Targets;
using NUnit.Framework;
using NzbDrone.Common.Disk;

namespace Chaptarr.Core.Test.Common
{
    [TestFixture]
    public class DiskTransferServiceFixture
    {
        private LoggingConfiguration _originalConfiguration;
        private string _tempDir;

        [SetUp]
        public void SetUp()
        {
            _originalConfiguration = LogManager.Configuration;
            _tempDir = Path.Combine(Path.GetTempPath(), "chaptarr-disk-transfer-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(_tempDir);
        }

        [TearDown]
        public void TearDown()
        {
            LogManager.Configuration = _originalConfiguration;
            LogManager.ReconfigExistingLoggers();

            if (_tempDir != null && Directory.Exists(_tempDir))
            {
                Directory.Delete(_tempDir, true);
            }
        }

        [Test]
        [Platform("Linux")]
        public void writable_folder_near_linux_path_limit_should_accept_a_short_book_name()
        {
            var folder = _tempDir;
            while (System.Text.Encoding.UTF8.GetByteCount(folder) < 4050)
            {
                folder = Path.Combine(folder, new string('a', Math.Min(200, 4050 - System.Text.Encoding.UTF8.GetByteCount(folder))));
            }

            Directory.CreateDirectory(folder);
            var book = Path.Combine(folder, "book.m4b");
            File.WriteAllText(book, "test");
            var disk = new HardlinkFailingDiskProvider(folder, _tempDir);
            Assert.That(disk.FolderWritable(folder), Is.True);
            Assert.That(Directory.GetFiles(folder), Is.EquivalentTo(new[] { book }));
        }

        [Test]
        public void hardlink_or_copy_should_log_info_when_hardlink_falls_back_to_copy()
        {
            var memoryTarget = ConfigureLogging();
            var sourceRoot = Path.Combine(_tempDir, "downloads");
            var targetRoot = Path.Combine(_tempDir, "library");
            Directory.CreateDirectory(sourceRoot);
            Directory.CreateDirectory(targetRoot);

            var sourcePath = Path.Combine(sourceRoot, "book.m4b");
            var targetPath = Path.Combine(targetRoot, "book.m4b");
            File.WriteAllText(sourcePath, "audiobook");

            var diskProvider = new HardlinkFailingDiskProvider(sourceRoot, targetRoot);
            var subject = new DiskTransferService(diskProvider, LogManager.GetLogger("DiskTransferService"));

            var result = subject.TransferFile(sourcePath, targetPath, TransferMode.HardLinkOrCopy);

            var combinedLogs = string.Join("\n", memoryTarget.Logs);

            Assert.Multiple(() =>
            {
                Assert.That(result, Is.EqualTo(TransferMode.Copy));
                Assert.That(diskProvider.HardlinkAttempts, Is.EqualTo(1));
                Assert.That(File.ReadAllText(targetPath), Is.EqualTo("audiobook"));
                Assert.That(combinedLogs, Does.Contain("Hardlink failed"));
                Assert.That(combinedLogs, Does.Contain("copying file instead"));
                Assert.That(combinedLogs, Does.Contain(sourceRoot));
                Assert.That(combinedLogs, Does.Contain(targetRoot));
                Assert.That(combinedLogs, Does.Contain("ext4"));
            });
        }

        [Test]
        [Platform("Linux")]
        public void move_should_preserve_unix_file_mode_in_writable_directories()
        {
            var source = Directory.CreateDirectory(Path.Combine(_tempDir, "downloads")).FullName;
            var target = Directory.CreateDirectory(Path.Combine(_tempDir, "library")).FullName;
            var original = Path.Combine(source, "book.m4b");
            var moved = Path.Combine(target, "book.m4b");
            File.WriteAllText(original, "audiobook");
            const UnixFileMode mode = UnixFileMode.UserRead | UnixFileMode.GroupRead | UnixFileMode.OtherRead;
            File.SetUnixFileMode(original, mode);
            var disk = new HardlinkFailingDiskProvider(source, target);
            var subject = new DiskTransferService(disk, LogManager.GetCurrentClassLogger());

            Assert.That(subject.TransferFile(original, moved, TransferMode.Move), Is.EqualTo(TransferMode.Move));
            Assert.That(File.Exists(original), Is.False);
            Assert.That(File.ReadAllText(moved), Is.EqualTo("audiobook"));
            Assert.That(File.GetUnixFileMode(moved), Is.EqualTo(mode));
        }

        [TestCase(false)]
        [TestCase(true)]
        [Platform("Linux")]
        public void unlink_should_leave_read_only_symlink_target_unchanged(bool removeFolder)
        {
            var folder = Directory.CreateDirectory(Path.Combine(_tempDir, "downloads")).FullName;
            var original = Path.Combine(_tempDir, "book.m4b");
            var link = Path.Combine(folder, "link.m4b");
            File.WriteAllText(original, "audiobook");
            File.SetUnixFileMode(original, UnixFileMode.UserRead);
            File.CreateSymbolicLink(link, original);
            var disk = new HardlinkFailingDiskProvider(folder, _tempDir);

            if (removeFolder)
            {
                disk.DeleteFolder(folder, true);
            }
            else
            {
                disk.DeleteFile(link);
            }

            Assert.That(File.Exists(link), Is.False);
            Assert.That(File.ReadAllText(original), Is.EqualTo("audiobook"));
            Assert.That(File.GetUnixFileMode(original), Is.EqualTo(UnixFileMode.UserRead));
        }

        [TestCase(".")]
        [TestCase("..")]
        public void folder_copy_uses_the_selected_directory_after_normalization(string component)
        {
            var source = Path.Combine(_tempDir, "source");
            var child = Path.Combine(source, "child");
            var sibling = Path.Combine(_tempDir, "sibling");
            var target = Path.Combine(_tempDir, "target");
            Directory.CreateDirectory(child);
            Directory.CreateDirectory(sibling);
            Directory.CreateDirectory(target);
            File.WriteAllText(Path.Combine(source, "book.m4b"), "selected");
            File.WriteAllText(Path.Combine(sibling, "unrelated.m4b"), "sibling");

            var alias = Path.Combine(component == ".." ? child : source, component);
            var disk = new HardlinkFailingDiskProvider(source, target);
            var subject = new DiskTransferService(disk, LogManager.GetCurrentClassLogger());

            subject.TransferFolder(alias, target, TransferMode.Copy);

            Assert.That(File.ReadAllText(Path.Combine(target, "book.m4b")), Is.EqualTo("selected"));
            Assert.That(Directory.GetFiles(target, "*", SearchOption.AllDirectories), Has.Length.EqualTo(1));
            Assert.That(File.ReadAllText(Path.Combine(sibling, "unrelated.m4b")), Is.EqualTo("sibling"));
        }

        [TestCase(false, false)]
        [TestCase(true, false)]
        [TestCase(true, true)]
        public void new_author_folder_move_checks_space_and_rolls_back_transfer_or_commit_failure(bool enoughSpace, bool failCommit)
        {
            var source = Directory.CreateDirectory(Path.Combine(_tempDir, "source")).FullName;
            var target = Path.Combine(_tempDir, "target");
            foreach (var name in new[] { "1.m4b", "2.m4b" })
            {
                File.WriteAllText(Path.Combine(source, name), name);
            }

            var disk = new Mock<IDiskProvider>();
            var fs = new FileSystem();
            disk.Setup(x => x.FolderExists(It.IsAny<string>())).Returns((string path) => Directory.Exists(path));
            disk.Setup(x => x.FileExists(It.IsAny<string>())).Returns((string path) => File.Exists(path));
            disk.Setup(x => x.GetFileInfos(source, false)).Returns(() => fs.DirectoryInfo.New(source).GetFiles().OrderBy(file => file.Name).ToList());
            disk.Setup(x => x.GetDirectoryInfos(source)).Returns(new List<IDirectoryInfo>());
            disk.Setup(x => x.GetAvailableSpace(It.IsAny<string>())).Returns(enoughSpace ? 100L : 0L);
            disk.Setup(x => x.CreateFolder(It.IsAny<string>())).Callback((string path) => Directory.CreateDirectory(path));
            disk.Setup(x => x.DeleteFolder(It.IsAny<string>(), It.IsAny<bool>()))
                .Callback((string path, bool recursive) => Directory.Delete(path, recursive));
            disk.Setup(x => x.MoveFile(It.IsAny<string>(), It.IsAny<string>(), false))
                .Callback((string from, string to, bool _) =>
                {
                    if (!failCommit && from == Path.Combine(source, "2.m4b"))
                    {
                        throw new IOException("example transfer failure");
                    }

                    File.Move(from, to);
                });

            var subject = new DiskTransferService(disk.Object, LogManager.GetCurrentClassLogger());

            if (failCommit)
            {
                Assert.Throws<InvalidOperationException>(() => subject.MoveFolderToNewPath(source, target, () =>
                {
                    Assert.That(Directory.GetFiles(target), Has.Length.EqualTo(2));
                    throw new InvalidOperationException("example database write failure");
                }));
            }
            else
            {
                Assert.Throws<IOException>(() => subject.MoveFolderToNewPath(source, target));
            }

            Assert.That(Directory.GetFiles(source), Has.Length.EqualTo(2));
            Assert.That(Directory.Exists(target), Is.False);
            if (!enoughSpace)
            {
                disk.Verify(x => x.MoveFile(It.IsAny<string>(), It.IsAny<string>(), false), Times.Never);
            }
        }

        private static MemoryTarget ConfigureLogging()
        {
            var memoryTarget = new MemoryTarget("memory")
            {
                Layout = "${level}|${logger}|${message}"
            };

            var config = new LoggingConfiguration();
            config.AddRule(LogLevel.Info, LogLevel.Fatal, memoryTarget, "DiskTransferService");

            LogManager.Configuration = config;
            LogManager.ReconfigExistingLoggers();

            return memoryTarget;
        }

        private sealed class HardlinkFailingDiskProvider : DiskProviderBase
        {
            private readonly string _sourceRoot;
            private readonly string _targetRoot;

            public HardlinkFailingDiskProvider(string sourceRoot, string targetRoot)
                : base(new FileSystem())
            {
                _sourceRoot = sourceRoot;
                _targetRoot = targetRoot;
            }

            public int HardlinkAttempts { get; private set; }

            public override long? GetAvailableSpace(string path) => throw new NotImplementedException();
            public override void InheritFolderPermissions(string filename) => throw new NotImplementedException();
            public override void SetEveryonePermissions(string filename) => throw new NotImplementedException();
            public override void SetFilePermissions(string path, string mask, string group) => throw new NotImplementedException();
            public override void SetPermissions(string path, string mask, string group) => throw new NotImplementedException();
            public override void CopyPermissions(string sourcePath, string targetPath)
            {
            }
            public override long? GetTotalSize(string path) => throw new NotImplementedException();

            public override bool TryCreateHardLink(string source, string destination)
            {
                HardlinkAttempts++;
                return false;
            }

            public override bool TryCreateRefLink(string source, string destination)
            {
                return false;
            }

            public override IMount GetMount(string path)
            {
                if (path.StartsWith(_sourceRoot, StringComparison.Ordinal))
                {
                    return new TestMount("downloads-mount", _sourceRoot, "ext4");
                }

                if (path.StartsWith(_targetRoot, StringComparison.Ordinal))
                {
                    return new TestMount("library-mount", _targetRoot, "ext4");
                }

                return null;
            }
        }

        private sealed class TestMount : IMount
        {
            public TestMount(string name, string rootDirectory, string driveFormat)
            {
                Name = name;
                RootDirectory = rootDirectory;
                DriveFormat = driveFormat;
                MountOptions = new MountOptions(new Dictionary<string, string>());
            }

            public long AvailableFreeSpace => 0;
            public string DriveFormat { get; }
            public DriveType DriveType => DriveType.Fixed;
            public bool IsReady => true;
            public MountOptions MountOptions { get; }
            public string Name { get; }
            public string RootDirectory { get; }
            public long TotalFreeSpace => 0;
            public long TotalSize => 0;
            public string VolumeLabel => Name;
            public string VolumeName => Name;
        }
    }
}
