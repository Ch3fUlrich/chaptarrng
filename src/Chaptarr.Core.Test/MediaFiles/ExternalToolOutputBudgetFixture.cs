using System;
using System.Linq;
using System.Reflection;
using System.Threading;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Common.EnvironmentInfo;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.MediaFiles;

namespace Chaptarr.Core.Test.MediaFiles
{
    [TestFixture]
    [Platform("Linux")]
    public class ExternalToolOutputBudgetFixture
    {
        [TestCase(false)]
        [TestCase(true)]
        public void noisy_child_process_is_stopped_without_retaining_unbounded_output(bool stderr)
        {
            var folders = new Mock<IAppFolderInfo>();
            folders.SetupGet(f => f.AppDataFolder).Returns(TestContext.CurrentContext.WorkDirectory);
            folders.SetupGet(f => f.StartUpFolder).Returns(TestContext.CurrentContext.TestDirectory);
            var service = new ExternalToolsService(new Mock<IConfigService>().Object, new Mock<IDiskProvider>().Object,
                folders.Object, LogManager.GetCurrentClassLogger());
            var execute = typeof(ExternalToolsService).GetMethod("ExecuteCommandDetailed", BindingFlags.NonPublic | BindingFlags.Instance);
            var result = (ExternalToolResult)execute.Invoke(service, new object[]
            {
                "/bin/sh", new[] { "-c", "head -c 6291456 /dev/zero" + (stderr ? " >&2" : string.Empty) },
                10000, null, CancellationToken.None, null, false
            });
            Assert.That(result.Succeeded, Is.False);
            Assert.That(result.TimedOut, Is.False);
            Assert.That(result.ErrorMessage, Does.Contain("output budget"));
            Assert.That(result.StandardOutput.Length + result.StandardError.Length, Is.LessThanOrEqualTo(ExternalToolsService.MaximumCapturedOutputChars));
        }

        [TestCase(false)]
        [TestCase(true)]
        public void verbose_m4b_process_completes_and_streams_all_output_while_retaining_a_bounded_tail(bool stderr)
        {
            var folders = new Mock<IAppFolderInfo>();
            folders.SetupGet(f => f.AppDataFolder).Returns(TestContext.CurrentContext.WorkDirectory);
            folders.SetupGet(f => f.StartUpFolder).Returns(TestContext.CurrentContext.TestDirectory);
            var service = new ExternalToolsService(new Mock<IConfigService>().Object, new Mock<IDiskProvider>().Object,
                folders.Object, LogManager.GetCurrentClassLogger());
            var execute = typeof(ExternalToolsService).GetMethod("ExecuteCommandDetailed", BindingFlags.NonPublic | BindingFlags.Instance);
            var streamedCharacters = 0L;
            var command = stderr
                ? "head -c 6291456 /dev/zero >&2; printf '\\nEND' >&2"
                : "head -c 6291456 /dev/zero; printf '\\nEND'";
            var arguments = new object[]
            {
                "/bin/sh", new[] { "-c", command }, 10000,
                (Action<string>)(chunk => Interlocked.Add(ref streamedCharacters, chunk.Length)),
                CancellationToken.None, null
            };

            // The optional retention mode is added to this internal process runner below. Keeping
            // this fixture compatible with the pre-fix signature lets the regression fail on the
            // old kill-on-overflow behavior instead of failing to compile.
            if (execute.GetParameters().Length > arguments.Length)
            {
                arguments = arguments.Concat(new object[] { true }).ToArray();
            }

            var result = (ExternalToolResult)execute.Invoke(service, arguments);

            Assert.Multiple(() =>
            {
                Assert.That(result.Succeeded, Is.True, result.ErrorMessage);
                Assert.That(result.TimedOut, Is.False);
                Assert.That(streamedCharacters, Is.GreaterThanOrEqualTo(6291460));
                Assert.That(result.StandardOutput.Length + result.StandardError.Length, Is.LessThanOrEqualTo(ExternalToolsService.MaximumCapturedOutputChars));
                Assert.That((stderr ? result.StandardError : result.StandardOutput), Does.EndWith("\nEND"));
            });
        }
    }
}
