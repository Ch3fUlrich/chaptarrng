using System;
using System.Collections.Generic;
using System.Linq;
using System.Xml.Linq;
using Moq;
using Newtonsoft.Json.Linq;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.ImportLists;
using NzbDrone.Core.ImportLists.SeriesWatch;
using NzbDrone.Core.MetadataSource;
using NzbDrone.Core.MetadataSource.Goodreads;
using NzbDrone.Core.MetadataSource.Hardcover;
using NzbDrone.Core.Parser;
using NzbDrone.Core.ThingiProvider.Status;

namespace Chaptarr.Core.Test.ImportLists
{
    [TestFixture]
    public class SeriesWatchImportListFixture
    {
        private sealed class StubImportListStatusService : IImportListStatusService
        {
            public int SuccessCount { get; private set; }
            public int FailureCount { get; private set; }
            public List<ImportListStatus> GetBlockedProviders() => new();
            public void RecordSuccess(int providerId) => SuccessCount++;
            public void RecordFailure(int providerId, TimeSpan minimumBackOff = default) => FailureCount++;
            public void RecordConnectionFailure(int providerId) { }
            public DateTime? GetLastSyncListInfo(int importListId) => null;
            public void UpdateListSyncStatus(int importListId) { }
        }

        private sealed class StubSeriesInfo : IProvideSeriesInfo
        {
            private readonly Dictionary<int, SeriesResource> _pages;

            public StubSeriesInfo(Dictionary<int, SeriesResource> pages)
            {
                _pages = pages;
            }

            public List<(int id, int page, bool useCache)> Calls { get; } = new();

            public SeriesResource GetSeriesInfo(int id, int page = 1, bool useCache = true)
            {
                Calls.Add((id, page, useCache));
                return _pages.TryGetValue(page, out var series)
                    ? series
                    : new SeriesResource { Works = new List<WorkResource>() };
            }
        }

        [Test]
        public void should_fetch_all_goodreads_members_and_keep_source_identity_across_pages()
        {
            var seriesInfo = new StubSeriesInfo(new Dictionary<int, SeriesResource>
            {
                [1] = new() { Works = new List<WorkResource> { BuildWork(9000000001, 7000000001, "First", 5000000001, "Author One") } },
                [2] = new() { Works = new List<WorkResource> { BuildWork(9000000002, 7000000002, "Extra", 5000000002, "Author Two") } }
            });
            var status = new StubImportListStatusService();
            var subject = CreateSubject(seriesInfo, new Mock<IHardcoverMetadataProxy>().Object, status,
                new SeriesWatchImportListSettings
                {
                    ProviderId = "gr:123",
                    MediaType = "ebook",
                    IncludeExtras = false,
                    MonitorEbooks = true
                });

            var items = subject.Fetch();

            Assert.That(items.Select(item => item.BookProviderId), Is.EqualTo(new[] { "gr:9000000001", "gr:9000000002" }));
            Assert.That(items.Select(item => item.AuthorProviderId), Is.EqualTo(new[] { "gr:5000000001", "gr:5000000002" }));
            Assert.That(seriesInfo.Calls, Is.EqualTo(new[] { (123, 1, false), (123, 2, false), (123, 3, false) }));
            Assert.That(status.SuccessCount, Is.EqualTo(1));
            Assert.That(status.FailureCount, Is.Zero);
        }

        [Test]
        public void should_fail_the_whole_goodreads_sync_when_a_member_lacks_author_identity()
        {
            var missingAuthor = BuildWork(11, 21, "No author", 0, string.Empty);
            var seriesInfo = new StubSeriesInfo(new Dictionary<int, SeriesResource>
            {
                [1] = new() { Works = new List<WorkResource> { BuildWork(10, 20, "Valid", 30, "Author"), missingAuthor } }
            });
            var status = new StubImportListStatusService();
            var subject = CreateSubject(seriesInfo, new Mock<IHardcoverMetadataProxy>().Object, status,
                new SeriesWatchImportListSettings { ProviderId = "gr:123", MediaType = "ebook", MonitorEbooks = true });

            Assert.Throws<InvalidOperationException>(() => subject.Fetch());
            Assert.That(status.SuccessCount, Is.Zero);
            Assert.That(status.FailureCount, Is.EqualTo(1));
        }

        [Test]
        public void should_reject_a_goodreads_watch_when_the_first_page_has_incomplete_member_identity()
        {
            var seriesInfo = new StubSeriesInfo(new Dictionary<int, SeriesResource>
            {
                [1] = new() { Works = new List<WorkResource> { BuildWork(11, 21, "No author", 0, string.Empty) } }
            });
            var subject = CreateSubject(seriesInfo, new Mock<IHardcoverMetadataProxy>().Object,
                new StubImportListStatusService(),
                new SeriesWatchImportListSettings { ProviderId = "gr:123", MediaType = "ebook", MonitorEbooks = true });

            Assert.That(subject.Test().IsValid, Is.False);
        }

        [TestCase(false, 100, false)]
        [TestCase(true, 101, true)]
        public void should_page_hardcover_members_and_include_extras_only_when_requested(bool includeExtras, int expectedCount, bool expectedExtra)
        {
            var offsets = new List<int>();
            var proxy = new Mock<IHardcoverMetadataProxy>();
            proxy.Setup(client => client.ExecuteSearchGraphQl(
                    "ChaptarrSeriesWatch",
                    It.IsAny<string>(),
                    It.IsAny<JObject>(),
                    false))
                .Returns((string _, string __, JObject variables, bool ___) =>
                {
                    var offset = (int)variables["offset"];
                    offsets.Add(offset);
                    return BuildHardcoverPage(offset);
                });

            var status = new StubImportListStatusService();
            var subject = CreateSubject(new StubSeriesInfo(new Dictionary<int, SeriesResource>()), proxy.Object, status,
                new SeriesWatchImportListSettings
                {
                    ProviderId = "hc:456",
                    MediaType = "audiobook",
                    IncludeExtras = includeExtras,
                    MonitorAudiobooks = true
                });

            var items = subject.Fetch();

            Assert.That(items, Has.Count.EqualTo(expectedCount));
            Assert.That(items.Any(item => item.BookProviderId == "hc:500"), Is.EqualTo(expectedExtra));
            Assert.That(items.All(item => item.AuthorProviderId.StartsWith("hc:", StringComparison.Ordinal)), Is.True);
            Assert.That(offsets, Is.EqualTo(new[] { 0, 100 }));
            Assert.That(status.SuccessCount, Is.EqualTo(1));
        }

        [Test]
        public void should_reject_hardcover_watch_when_first_page_member_identity_or_count_is_incomplete()
        {
            var proxy = new Mock<IHardcoverMetadataProxy>();
            proxy.Setup(client => client.ExecuteSearchGraphQl(
                    "ChaptarrSeriesWatch",
                    It.IsAny<string>(),
                    It.IsAny<JObject>(),
                    false))
                .Returns((string _, string __, JObject variables, bool ___) =>
                {
                    var page = BuildHardcoverPage((int)variables["offset"]);
                    if ((int)variables["offset"] == 0)
                    {
                        ((JObject)page["series"][0]["book_series"][0]["book"]).Remove("contributions");
                    }

                    return page;
                });
            var subject = CreateSubject(new StubSeriesInfo(new Dictionary<int, SeriesResource>()), proxy.Object,
                new StubImportListStatusService(),
                new SeriesWatchImportListSettings
                {
                    ProviderId = "hc:456",
                    MediaType = "ebook",
                    MonitorEbooks = true
                });

            Assert.That(subject.Test().IsValid, Is.False);
        }

        [Test]
        public void should_fail_hardcover_sync_when_a_later_page_is_short_of_the_reported_total()
        {
            var proxy = new Mock<IHardcoverMetadataProxy>();
            proxy.Setup(client => client.ExecuteSearchGraphQl(
                    "ChaptarrSeriesWatch",
                    It.IsAny<string>(),
                    It.IsAny<JObject>(),
                    false))
                .Returns((string _, string __, JObject variables, bool ___) =>
                {
                    if ((int)variables["offset"] == 0)
                    {
                        return BuildHardcoverPage(0);
                    }

                    return new JObject
                    {
                        ["series"] = new JArray
                        {
                            new JObject
                            {
                                ["id"] = 456,
                                ["books_count"] = 101,
                                ["primary_books_count"] = 100,
                                ["book_series"] = new JArray()
                            }
                        }
                    };
                });
            var status = new StubImportListStatusService();
            var subject = CreateSubject(new StubSeriesInfo(new Dictionary<int, SeriesResource>()), proxy.Object, status,
                new SeriesWatchImportListSettings
                {
                    ProviderId = "hc:456",
                    MediaType = "ebook",
                    MonitorEbooks = true
                });

            Assert.Throws<InvalidOperationException>(() => subject.Fetch());
            Assert.That(status.SuccessCount, Is.Zero);
            Assert.That(status.FailureCount, Is.EqualTo(1));
        }

        private static SeriesWatchImportList CreateSubject(
            IProvideSeriesInfo seriesInfo,
            IHardcoverMetadataProxy hardcover,
            StubImportListStatusService status,
            SeriesWatchImportListSettings settings)
        {
            return new SeriesWatchImportList(
                seriesInfo,
                hardcover,
                status,
                configService: null,
                parsingService: null,
                logger: LogManager.GetCurrentClassLogger())
            {
                Definition = new ImportListDefinition
                {
                    Id = 1,
                    Name = "Series watch fixture",
                    Settings = settings
                }
            };
        }

        private static JObject BuildHardcoverPage(int offset)
        {
            var members = new JArray();
            if (offset == 0)
            {
                for (var id = 1; id <= 99; id++)
                {
                    members.Add(BuildHardcoverMember(id, true));
                }

                members.Add(BuildHardcoverMember(500, false));
            }
            else
            {
                members.Add(BuildHardcoverMember(100, true));
            }

            return new JObject
            {
                ["series"] = new JArray
                {
                    new JObject
                    {
                        ["id"] = 456,
                        ["books_count"] = 101,
                        ["primary_books_count"] = 100,
                        ["book_series"] = members
                    }
                }
            };
        }

        private static JObject BuildHardcoverMember(int id, bool featured)
        {
            return new JObject
            {
                ["featured"] = featured,
                ["book"] = new JObject
                {
                    ["id"] = id,
                    ["title"] = $"Book {id}",
                    ["contributions"] = new JArray
                    {
                        new JObject
                        {
                            ["contribution"] = "Author",
                            ["author"] = new JObject { ["id"] = 900 + id, ["name"] = $"Author {id}" }
                        }
                    }
                }
            };
        }

        private static WorkResource BuildWork(long workId, long editionId, string title, long authorId, string authorName)
        {
            var work = new WorkResource();
            work.Parse(XElement.Parse($@"
<work>
  <id>{workId}</id>
  <original_title>{title}</original_title>
  <best_book>
    <id>{editionId}</id>
    <title>{title}</title>
    <author>
      <id>{authorId}</id>
      <name>{authorName}</name>
    </author>
  </best_book>
</work>"));
            return work;
        }
    }
}
