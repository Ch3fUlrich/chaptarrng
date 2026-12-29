using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using NUnit.Framework;
using NzbDrone.Common.Disk;

namespace Chaptarr.Core.Test.Common
{
    [TestFixture]
    [Platform("Linux")]
    public class NoReplaceRenameFixture
    {
        [Test]
        public void transfer_cleanup_does_not_delete_a_destination_created_during_rename()
        {
            var folder = Directory.CreateTempSubdirectory("example-rename-cleanup-");
            try
            {
                var source = Path.Combine(folder.FullName, "source.m4b");
                var target = Path.Combine(folder.FullName, "target.m4b");
                File.WriteAllText(source, "source");
                var disk = new Moq.Mock<IDiskProvider>();
                disk.Setup(x => x.GetFileSize(source)).Returns(6);
                disk.Setup(x => x.FileExists(source)).Returns(true);
                // The destination appears after the existence check and before the native rename.
                disk.Setup(x => x.GetMount(target))
                    .Callback(() => File.WriteAllText(target, "other writer"))
                    .Returns((IMount)null);
                disk.Setup(x => x.DeleteFile(target)).Callback(() => File.Delete(target));
                var service = new DiskTransferService(disk.Object, NLog.LogManager.GetCurrentClassLogger());

                Assert.Throws<DestinationAlreadyExistsException>(() => service.TransferFile(source, target, TransferMode.Move));
                Assert.That(File.ReadAllText(target), Is.EqualTo("other writer"));
                Assert.That(File.ReadAllText(source), Is.EqualTo("source"));
            }
            finally
            {
                folder.Delete(recursive: true);
            }
        }

        [Test]
        public async Task simultaneous_renames_keep_the_winner_and_every_losing_source()
        {
            var folder = Directory.CreateTempSubdirectory("example-rename-");
            try
            {
                var target = Path.Combine(folder.FullName, "target.m4b");
                var sources = Enumerable.Range(0, 16).Select(number => Path.Combine(folder.FullName, $"{number}.m4b")).ToArray();
                foreach (var source in sources)
                {
                    File.WriteAllText(source, Path.GetFileName(source));
                }

                using var start = new ManualResetEventSlim();
                var tasks = sources.Select(source => Task.Run(() =>
                {
                    start.Wait();
                    try
                    {
                        return NoReplaceRename.TryLinux(source, target);
                    }
                    catch (DestinationAlreadyExistsException)
                    {
                        return false;
                    }
                })).ToArray();
                start.Set();
                var outcomes = await Task.WhenAll(tasks);
                Assert.That(outcomes.Count(result => result), Is.EqualTo(1));
                var winner = Array.IndexOf(outcomes, true);
                Assert.That(File.ReadAllText(target), Is.EqualTo(Path.GetFileName(sources[winner])));
                Assert.That(sources.Where(File.Exists), Is.EquivalentTo(sources.Where((_, index) => index != winner)));
            }
            finally
            {
                folder.Delete(recursive: true);
            }
        }
    }
}
