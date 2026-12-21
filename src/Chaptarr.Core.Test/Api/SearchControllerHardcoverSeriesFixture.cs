using System.Collections.Generic;
using System.Linq;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.MediaCover;
using NzbDrone.Core.MetadataSource;
using NzbDrone.Core.Organizer;
using Chaptarr.Api.V1.Search;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class SearchControllerHardcoverSeriesFixture
    {
        [Test]
        public void should_map_provider_series_metadata_and_covers_without_a_fake_local_id()
        {
            var searchSeries = NewSearchSeries();
            var seriesService = new Mock<ISeriesService>();
            seriesService.Setup(service => service.FindById(It.IsAny<List<string>>()))
                .Returns(new List<Series>());
            var controller = CreateController(searchSeries, seriesService.Object, out var seriesLookup);

            var response = controller.Search("Fixture Saga", "hardcover").Value.Single();

            Assert.Multiple(() =>
            {
                Assert.That(response.Series.TitleSlug, Is.EqualTo("fixture-saga"));
                Assert.That(response.Series.WorkCount, Is.EqualTo(18));
                Assert.That(response.Series.PrimaryWorkCount, Is.EqualTo(17));
                Assert.That(response.Series.Images.Select(image => image.Url),
                    Is.EqualTo(new[] { "proxy:https://images.example/101.jpg", "proxy:https://images.example/102.jpg" }));
                Assert.That(response.Series.LocalSeriesId, Is.Null);
                Assert.That(response.Series.IsExistingSeries, Is.False);
                Assert.That(response.ExistingLocalId, Is.Null);
            });

            seriesLookup.Verify(service => service.FindById(new List<string> { "hc:66" }), Times.Once);
        }

        [Test]
        public void should_match_native_hardcover_series_to_the_canonical_local_row()
        {
            var searchSeries = NewSearchSeries();
            var seriesService = new Mock<ISeriesService>();
            seriesService.Setup(service => service.FindById(It.IsAny<List<string>>()))
                .Returns(new List<Series>
                {
                    new()
                    {
                        Id = 34,
                        HardcoverSeriesId = "hc:66",
                        TitleSlug = "fixture-saga-narrated",
                        Narrator = "Example Narrator",
                        BaseSeriesId = "33"
                    },
                    new()
                    {
                        Id = 33,
                        HardcoverSeriesId = "hc:66",
                        TitleSlug = "fixture-saga",
                        MediaType = BookMediaType.Ebook
                    }
                });
            seriesService.Setup(service => service.GetSingleAuthorId(33)).Returns(71);
            var controller = CreateController(searchSeries, seriesService.Object, out _);

            var response = controller.Search("Fixture Saga", "hardcover").Value.Single();

            Assert.Multiple(() =>
            {
                Assert.That(response.ForeignId, Is.EqualTo("hc:66"));
                Assert.That(response.ExistingLocalId, Is.EqualTo(33));
                Assert.That(response.Series.LocalSeriesId, Is.EqualTo("33"));
                Assert.That(response.Series.TitleSlug, Is.EqualTo("fixture-saga"));
                Assert.That(response.Series.IsExistingSeries, Is.True);
                Assert.That(response.Series.LocalAuthorId, Is.EqualTo(71));
                Assert.That(response.Series.MediaType, Is.EqualTo("ebook"));
            });
        }

        private static Series NewSearchSeries()
        {
            return new Series
            {
                HardcoverSeriesId = "hc:66",
                Title = "Fixture Saga",
                TitleSlug = "fixture-saga",
                WorkCount = 18,
                PrimaryWorkCount = 17,
                SeriesBooks = new List<SeriesBook>
                {
                    new() { BookId = "hc:101", Title = "Native Book 101", CoverUrl = "https://images.example/101.jpg" },
                    new() { BookId = "hc:102", Title = "Native Book 102", CoverUrl = "https://images.example/102.jpg" }
                }
            };
        }

        private static SearchController CreateController(Series searchSeries, ISeriesService seriesService, out Mock<ISeriesService> seriesLookup)
        {
            var searchProxy = new Mock<ISearchForNewEntity>();
            searchProxy.Setup(proxy => proxy.SearchForNewEntity("Fixture Saga", "hardcover", null))
                .Returns(new List<object> { searchSeries });

            seriesLookup = Mock.Get(seriesService);
            var coverProxy = new Mock<IMediaCoverProxy>();
            coverProxy.Setup(proxy => proxy.RegisterUrl(It.IsAny<string>()))
                .Returns<string>(url => $"proxy:{url}");

            return new SearchController(
                searchProxy.Object,
                Mock.Of<IBuildFileNames>(),
                Mock.Of<IMapCoversToLocal>(),
                coverProxy.Object,
                Mock.Of<IAuthorService>(),
                Mock.Of<IBookService>(),
                seriesService: seriesService)
            {
                ControllerContext = new ControllerContext { HttpContext = new DefaultHttpContext() }
            };
        }
    }
}
