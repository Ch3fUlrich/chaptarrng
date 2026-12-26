using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using Chaptarr.Api.V1.Books;
using NUnit.Framework;
using NzbDrone.Common.Serializer;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    [NonParallelizable]
    public class BookListFilteredMeasurementFixture
    {
        private const int BookCount = 137000;
        private const int LargestAuthorCount = 2000;

        [Test]
        [Explicit]
        public void largest_author() => Measure(controller => controller.GetBooks(1, null, null), LargestAuthorCount);

        [Test]
        [Explicit]
        public void ten_thousand_book_ids() => Measure(controller => controller.GetBooks(null, Enumerable.Range(1, 10000).ToList(), null), 10000);

        [Test]
        [Explicit]
        public void ebook_media_type() => Measure(controller => controller.GetBooks(null, null, null, mediaType: "ebook"), 102750);

        [Test]
        [Explicit]
        public void limit_one_hundred() => Measure(controller => controller.GetBooks(null, null, null, limit: 100), 100);

        private static void Measure(Func<BookController, IEnumerable<BookResource>> request, int expectedCount)
        {
            BookListSyntheticDatabase.WithLibrary(BookCount, LargestAuthorCount, (library, _) =>
            {
                using var process = Process.GetCurrentProcess();
                using var done = new ManualResetEventSlim();
                GC.Collect();
                GC.WaitForPendingFinalizers();
                GC.Collect();
                process.Refresh();
                var baselineManaged = GC.GetTotalMemory(false);
                var baselineWorkingSet = process.WorkingSet64;
                var peakManaged = baselineManaged;
                var peakWorkingSet = baselineWorkingSet;
                void Sample()
                {
                    peakManaged = Math.Max(peakManaged, GC.GetTotalMemory(false));
                    process.Refresh();
                    peakWorkingSet = Math.Max(peakWorkingSet, process.WorkingSet64);
                }

                var sampler = new Thread(() =>
                {
                    do
                    {
                        Sample();
                    }
                    while (!done.Wait(5));
                });

                var count = 0;
                IEnumerable<BookResource> CountRows(IEnumerable<BookResource> rows)
                {
                    foreach (var row in rows)
                    {
                        count++;
                        yield return row;
                    }
                }

                var timer = Stopwatch.StartNew();
                sampler.Start();
                try
                {
                    STJson.SerializeAsync(CountRows(request(library.Controller)), Stream.Null).GetAwaiter().GetResult();
                }
                finally
                {
                    timer.Stop();
                    done.Set();
                    sampler.Join();
                    Sample();
                    TestContext.Progress.WriteLine(FormattableString.Invariant(
                        $"rows={count} elapsed_ms={timer.Elapsed.TotalMilliseconds:F1} baseline_managed_bytes={baselineManaged} peak_sampled_managed_bytes={peakManaged} baseline_working_set_bytes={baselineWorkingSet} peak_sampled_working_set_bytes={peakWorkingSet} process_lifetime_peak_working_set_bytes={process.PeakWorkingSet64}"));
                }

                Assert.That(count, Is.EqualTo(expectedCount));
            });
        }
    }
}
