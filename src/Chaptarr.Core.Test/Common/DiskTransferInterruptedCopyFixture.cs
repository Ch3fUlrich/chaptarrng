using System;
using System.Diagnostics;
using System.IO;
using System.IO.Abstractions;
using System.Linq;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Core.MediaFiles;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.Common
{
    [TestFixture]
    public class DiskTransferInterruptedCopyFixture
    {
        private const string WorkerFolder = "CHAPTARR_TEST_COPY_CRASH_FOLDER";

        [TestCase(1)]
        [TestCase(2)]
        [Platform("Linux")]
        public void killed_copy_is_invisible_and_the_same_target_can_be_retried(int parts)
        {
            var root = Directory.CreateTempSubdirectory("synthetic-copy-").FullName;
            var library = Directory.CreateDirectory(Path.Combine(root, "library")).FullName;
            var source = Path.Combine(root, "source.mp3");
            var target = Path.Combine(library, "target.mp3");
            var unrelated = Path.Combine(library, ".unrelated.chaptarr-import.partial~");
            File.WriteAllText(source, "synthetic audio bytes");
            File.WriteAllText(unrelated, "unrelated");
            var disk = BuildDisk();
            var logger = LogManager.GetCurrentClassLogger();
            var transfer = new DiskTransferService(disk, logger);
            var scan = new DiskScanService(null, disk, null, null, null, null, null, null, null,
                Mock.Of<IRootFolderService>(), null, null, null, logger);
            var start = new ProcessStartInfo(Environment.GetEnvironmentVariable("DOTNET_HOST_PATH") ?? "dotnet") { UseShellExecute = false };
            start.ArgumentList.Add("vstest");
            start.ArgumentList.Add(typeof(DiskTransferInterruptedCopyFixture).Assembly.Location);
            start.ArgumentList.Add("--TestCaseFilter:FullyQualifiedName~copy_crash_worker");
            start.Environment[WorkerFolder] = root;

            try
            {
                if (parts == 2)
                {
                    transfer.TransferFile(source, Path.Combine(library, "sibling.mp3"), TransferMode.Copy);
                }

                using var worker = Process.Start(start);
                try
                {
                    Assert.That(SpinWait.SpinUntil(() => File.Exists(Path.Combine(root, "ready")) || worker.HasExited,
                        TimeSpan.FromSeconds(30)), Is.True, "copy worker did not reach the gate");
                    Assert.That(worker.HasExited, Is.False, "copy worker exited before reaching the gate");
                    worker.Kill(entireProcessTree: true);
                    Assert.That(worker.WaitForExit(10000), Is.True);
                    Assert.That(worker.ExitCode, Is.Not.Zero);
                }
                finally
                {
                    if (!worker.HasExited)
                    {
                        worker.Kill(entireProcessTree: true);
                        worker.WaitForExit();
                    }
                }

                Assert.That(scan.GetBookFiles(library), Has.Length.EqualTo(parts - 1));
                Assert.That(Directory.GetFiles(library), Has.Length.EqualTo(parts + 1));
                transfer.TransferFile(source, target, TransferMode.Copy);

                Assert.That(scan.GetBookFiles(library), Has.Length.EqualTo(parts));
                Assert.That(File.ReadAllBytes(target), Is.EqualTo(File.ReadAllBytes(source)));
                Assert.That(File.ReadAllText(unrelated), Is.EqualTo("unrelated"));
                Assert.That(Directory.GetFiles(library), Has.Length.EqualTo(parts + 1));
            }
            finally
            {
                Directory.Delete(root, recursive: true);
            }
        }

        [Test]
        public void copy_crash_worker()
        {
            var root = Environment.GetEnvironmentVariable(WorkerFolder);
            if (string.IsNullOrEmpty(root))
            {
                Assert.Ignore("Only the interrupted-copy fixture starts this worker.");
            }

            var disk = BuildDisk((source, destination) =>
            {
                File.WriteAllBytes(destination, File.ReadAllBytes(source).Take(3).ToArray());
                File.WriteAllText(Path.Combine(root, "ready"), string.Empty);
                Thread.Sleep(Timeout.Infinite);
            });
            var transfer = new DiskTransferService(disk, LogManager.GetCurrentClassLogger());
            transfer.TransferFile(Path.Combine(root, "source.mp3"), Path.Combine(root, "library", "target.mp3"), TransferMode.Copy);
        }

        private static IDiskProvider BuildDisk(Action<string, string> copy = null)
        {
            var disk = new Mock<IDiskProvider>();
            var fs = new FileSystem();
            disk.Setup(provider => provider.FileExists(It.IsAny<string>())).Returns((string path) => File.Exists(path));
            disk.Setup(provider => provider.FolderExists(It.IsAny<string>())).Returns((string path) => Directory.Exists(path));
            disk.Setup(provider => provider.GetFileSize(It.IsAny<string>())).Returns((string path) => new FileInfo(path).Length);
            disk.Setup(provider => provider.GetFileInfos(It.IsAny<string>(), It.IsAny<bool>()))
                .Returns((string path, bool _) => fs.DirectoryInfo.New(path).GetFiles().ToList());
            disk.Setup(provider => provider.DeleteFile(It.IsAny<string>())).Callback((string path) => File.Delete(path));
            disk.Setup(provider => provider.CopyFile(It.IsAny<string>(), It.IsAny<string>(), false))
                .Callback((string source, string destination, bool _) => (copy ?? File.Copy)(source, destination));
            return disk.Object;
        }
    }
}
