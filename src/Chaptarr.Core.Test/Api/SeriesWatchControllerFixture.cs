using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Chaptarr.Api.V1.Series;
using FluentValidation.Results;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.ImportLists;
using NzbDrone.Core.ImportLists.SeriesWatch;
using NzbDrone.Core.Profiles.Metadata;
using NzbDrone.Core.Profiles.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    public class SeriesWatchControllerFixture
    {
        [Test]
        public async Task should_upsert_one_series_watch_and_disable_it_without_deleting_history()
        {
            var definitions = new List<ImportListDefinition>();
            var createCount = 0;
            var factory = new Mock<IImportListFactory>();
            factory.Setup(value => value.All()).Returns(() => definitions.ToList());
            factory.Setup(value => value.Test(It.IsAny<ImportListDefinition>())).Returns(new ValidationResult());
            factory.Setup(value => value.Create(It.IsAny<ImportListDefinition>()))
                .Returns((ImportListDefinition definition) =>
                {
                    createCount++;
                    definition.Id = 12;
                    definitions.Add(definition);
                    return definition;
                });
            factory.Setup(value => value.Update(It.IsAny<ImportListDefinition>()))
                .Callback((ImportListDefinition definition) =>
                {
                    var index = definitions.FindIndex(item => item.Id == definition.Id);
                    definitions[index] = definition;
                });

            var rootFolders = new Mock<IRootFolderService>();
            rootFolders.Setup(value => value.All()).Returns(new List<RootFolder>
            {
                new() { Id = 1, Path = "/books", FolderType = FolderType.Mixed }
            });
            var qualityProfiles = new Mock<IQualityProfileService>();
            qualityProfiles.Setup(value => value.GetByType(ProfileType.Ebook)).Returns(new List<QualityProfile>
            {
                new() { Id = 2, ProfileType = ProfileType.Ebook }
            });
            var metadataProfiles = new Mock<IMetadataProfileService>();
            metadataProfiles.Setup(value => value.All()).Returns(new List<MetadataProfile>
            {
                new() { Id = 3, ProfileType = MetadataProfileType.General }
            });

            var controller = CreateController(factory.Object, rootFolders.Object, qualityProfiles.Object, metadataProfiles.Object);
            var request = new SeriesWatchRequestResource
            {
                Enabled = true,
                IncludeExtras = false,
                RootFolder = "/books",
                QualityProfileId = 2,
                MetadataProfileId = 3,
                SearchForMissing = true,
                ProviderId = "gr:456",
                MediaType = "ebook"
            };

            var created = await controller.SetWatch(request);
            var updated = await controller.SetWatch(request);
            request.Enabled = false;
            var stopped = await controller.SetWatch(request);

            Assert.That(createCount, Is.EqualTo(1));
            Assert.That(definitions, Has.Count.EqualTo(1));
            Assert.That(definitions[0].EnableAutomaticAdd, Is.False);
            Assert.That(definitions[0].ShouldMonitor, Is.EqualTo(ImportListMonitorType.SpecificBook));
            Assert.That(definitions[0].ShouldMonitorExisting, Is.True);
            Assert.That(definitions[0].ShouldSearch, Is.True);
            Assert.That(definitions[0].MonitorNewItems, Is.EqualTo(NzbDrone.Core.Books.NewItemMonitorTypes.None));
            var settings = (SeriesWatchImportListSettings)definitions[0].Settings;
            Assert.That(settings.MonitorEbooks, Is.True);
            Assert.That(settings.MonitorAudiobooks, Is.False);
            Assert.That(settings.IncludeExtras, Is.True, "Goodreads does not distinguish primary members from extras");
            Assert.That(GetResponse(created).WatchId, Is.EqualTo(12));
            Assert.That(GetResponse(updated).Enabled, Is.True);
            Assert.That(GetResponse(stopped).Enabled, Is.False);
            Assert.That(GetResponse(stopped).WatchId, Is.EqualTo(12));
            factory.Verify(value => value.Update(It.IsAny<ImportListDefinition>()), Times.Once);
            factory.Verify(value => value.Test(It.IsAny<ImportListDefinition>()), Times.Once,
                "an identical retry should reuse the already-enabled watch without fetching the provider again");
        }

        [Test]
        public async Task should_keep_audiobook_and_ebook_watches_separate_for_the_same_provider()
        {
            var definitions = new List<ImportListDefinition>();
            var nextId = 1;
            var factory = new Mock<IImportListFactory>();
            factory.Setup(value => value.All()).Returns(() => definitions.ToList());
            factory.Setup(value => value.Test(It.IsAny<ImportListDefinition>())).Returns(new ValidationResult());
            factory.Setup(value => value.Create(It.IsAny<ImportListDefinition>()))
                .Returns((ImportListDefinition definition) =>
                {
                    definition.Id = nextId++;
                    definitions.Add(definition);
                    return definition;
                });
            var rootFolders = new Mock<IRootFolderService>();
            rootFolders.Setup(value => value.All()).Returns(new List<RootFolder>
            {
                new() { Id = 1, Path = "/books", FolderType = FolderType.Mixed }
            });
            var qualityProfiles = new Mock<IQualityProfileService>();
            qualityProfiles.Setup(value => value.GetByType(It.IsAny<ProfileType>()))
                .Returns((ProfileType type) => new List<QualityProfile> { new() { Id = (int)type, ProfileType = type } });
            var metadataProfiles = new Mock<IMetadataProfileService>();
            metadataProfiles.Setup(value => value.All()).Returns(new List<MetadataProfile>
            {
                new() { Id = 3, ProfileType = MetadataProfileType.General }
            });
            var controller = CreateController(factory.Object, rootFolders.Object, qualityProfiles.Object, metadataProfiles.Object);

            await controller.SetWatch(BuildRequest("hc:456", "ebook", 2));
            await controller.SetWatch(BuildRequest("hc:456", "audiobook", 1));

            Assert.That(definitions, Has.Count.EqualTo(2));
            Assert.That(definitions.Select(item => ((SeriesWatchImportListSettings)item.Settings).MediaType), Is.EquivalentTo(new[] { "ebook", "audiobook" }));
        }

        private static SeriesWatchRequestResource BuildRequest(string providerId, string mediaType, int qualityProfileId)
        {
            return new SeriesWatchRequestResource
            {
                Enabled = true,
                RootFolder = "/books",
                QualityProfileId = qualityProfileId,
                MetadataProfileId = 3,
                ProviderId = providerId,
                MediaType = mediaType
            };
        }

        private static SeriesWatchController CreateController(
            IImportListFactory factory,
            IRootFolderService rootFolders,
            IQualityProfileService qualityProfiles,
            IMetadataProfileService metadataProfiles)
        {
            return new SeriesWatchController(factory, rootFolders, qualityProfiles, metadataProfiles)
            {
                ControllerContext = new ControllerContext { HttpContext = new DefaultHttpContext() }
            };
        }

        private static SeriesWatchResponseResource GetResponse(ActionResult<SeriesWatchResponseResource> result)
        {
            return result.Result is OkObjectResult response
                ? (SeriesWatchResponseResource)response.Value
                : result.Value;
        }
    }
}
