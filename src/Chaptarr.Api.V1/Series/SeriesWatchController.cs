using System;
using System.Globalization;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Chaptarr.Http;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;
using NzbDrone.Core.ImportLists;
using NzbDrone.Core.ImportLists.SeriesWatch;
using NzbDrone.Core.Profiles.Metadata;
using NzbDrone.Core.Profiles.Qualities;
using NzbDrone.Core.RootFolders;

namespace Chaptarr.Api.V1.Series
{
    [V1ApiController("series/watch")]
    public class SeriesWatchController : Controller
    {
        private static readonly SemaphoreSlim WatchLock = new(1, 1);

        private readonly IImportListFactory _importListFactory;
        private readonly IRootFolderService _rootFolderService;
        private readonly IQualityProfileService _qualityProfileService;
        private readonly IMetadataProfileService _metadataProfileService;

        public SeriesWatchController(
            IImportListFactory importListFactory,
            IRootFolderService rootFolderService,
            IQualityProfileService qualityProfileService,
            IMetadataProfileService metadataProfileService)
        {
            _importListFactory = importListFactory;
            _rootFolderService = rootFolderService;
            _qualityProfileService = qualityProfileService;
            _metadataProfileService = metadataProfileService;
        }

        [HttpGet("capabilities")]
        [Produces("application/json")]
        public object GetCapabilities()
        {
            return new
            {
                version = 1,
                futureBooks = true,
                providers = new[] { "hc", "gr" }
            };
        }

        [HttpGet]
        [Produces("application/json")]
        public ActionResult<SeriesWatchResponseResource> GetWatch([FromQuery] string providerId, [FromQuery] string mediaType)
        {
            if (!TryNormalizeProviderId(providerId, out var normalizedProviderId, out var provider) ||
                !TryNormalizeMediaType(mediaType, out var normalizedMediaType))
            {
                return BadRequest(new ApiErrorResource { Error = "A supported providerId and mediaType are required" });
            }

            var matches = FindWatches(normalizedProviderId, normalizedMediaType);
            if (matches.Length > 1)
            {
                return Conflict(new ApiErrorResource { Error = "Multiple series watches exist for this provider and media type" });
            }

            var definition = matches.SingleOrDefault();
            return Ok(ToResponse(definition, provider));
        }

        [HttpPut]
        [Consumes("application/json")]
        [Produces("application/json")]
        public async Task<ActionResult<SeriesWatchResponseResource>> SetWatch([FromBody] SeriesWatchRequestResource request)
        {
            if (request == null ||
                !TryNormalizeProviderId(request.ProviderId, out var providerId, out var provider) ||
                !TryNormalizeMediaType(request.MediaType, out var mediaType))
            {
                return BadRequest(new ApiErrorResource { Error = "A supported providerId and mediaType are required" });
            }

            await WatchLock.WaitAsync(HttpContext.RequestAborted);
            try
            {
                var matches = FindWatches(providerId, mediaType);
                if (matches.Length > 1)
                {
                    return Conflict(new ApiErrorResource { Error = "Multiple series watches exist for this provider and media type" });
                }

                var existing = matches.SingleOrDefault();
                if (!request.Enabled)
                {
                    if (existing != null && existing.EnableAutomaticAdd)
                    {
                        existing.EnableAutomaticAdd = false;
                        _importListFactory.Update(existing);
                    }

                    return Ok(ToResponse(existing, provider));
                }

                var validationError = ValidateEnabledRequest(request, mediaType);
                if (validationError != null)
                {
                    return BadRequest(new ApiErrorResource { Error = validationError });
                }

                var includeExtras = provider == "gr" || request.IncludeExtras;
                if (IsSameEnabledWatch(existing, providerId, mediaType, includeExtras, request))
                {
                    return Ok(ToResponse(existing, provider));
                }

                var settings = new SeriesWatchImportListSettings
                {
                    ProviderId = providerId,
                    MediaType = mediaType,
                    IncludeExtras = includeExtras,
                    MonitorAudiobooks = mediaType == "audiobook",
                    MonitorEbooks = mediaType == "ebook",
                    AudiobookRootFolderPath = mediaType == "audiobook" ? request.RootFolder : null,
                    EbookRootFolderPath = mediaType == "ebook" ? request.RootFolder : null,
                    AudiobookQualityProfileId = mediaType == "audiobook" ? request.QualityProfileId : 0,
                    EbookQualityProfileId = mediaType == "ebook" ? request.QualityProfileId : 0,
                    AudiobookMetadataProfileId = mediaType == "audiobook" ? request.MetadataProfileId : 0,
                    EbookMetadataProfileId = mediaType == "ebook" ? request.MetadataProfileId : 0
                };

                var definition = existing ?? new ImportListDefinition();
                definition.Name = $"Series watch {providerId} ({mediaType})";
                definition.Implementation = nameof(SeriesWatchImportList);
                definition.Settings = settings;
                definition.EnableAutomaticAdd = true;
                definition.ShouldMonitor = ImportListMonitorType.SpecificBook;
                definition.ShouldMonitorExisting = true;
                definition.ShouldSearch = request.SearchForMissing;
                // Future author-wide additions are managed by Chaptarr's normal
                // author policy. This list only monitors the returned series books.
                definition.MonitorNewItems = NewItemMonitorTypes.None;
                definition.RootFolderPath = request.RootFolder;
                definition.QualityProfileId = request.QualityProfileId;
                definition.MetadataProfileId = request.MetadataProfileId;

                var providerTest = _importListFactory.Test(definition);
                if (!providerTest.IsValid)
                {
                    return BadRequest(new ApiErrorResource
                    {
                        Error = "The selected provider did not return a complete series"
                    });
                }

                if (existing == null)
                {
                    existing = _importListFactory.Create(definition);
                }
                else
                {
                    _importListFactory.Update(definition);
                    existing = definition;
                }

                return Ok(ToResponse(existing, provider));
            }
            finally
            {
                WatchLock.Release();
            }
        }

        private ImportListDefinition[] FindWatches(string providerId, string mediaType)
        {
            return _importListFactory.All()
                .Where(definition => definition.Implementation == nameof(SeriesWatchImportList))
                .Where(definition => definition.Settings is SeriesWatchImportListSettings settings &&
                                     string.Equals(settings.ProviderId, providerId, StringComparison.OrdinalIgnoreCase) &&
                                     string.Equals(settings.MediaType, mediaType, StringComparison.OrdinalIgnoreCase))
                .OrderBy(definition => definition.Id)
                .ToArray();
        }

        private static SeriesWatchResponseResource ToResponse(ImportListDefinition definition, string provider)
        {
            var settings = definition?.Settings as SeriesWatchImportListSettings;
            return new SeriesWatchResponseResource
            {
                Enabled = definition?.EnableAutomaticAdd == true,
                WatchId = definition?.Id > 0 ? definition.Id : null,
                IncludeExtras = provider == "gr" || settings?.IncludeExtras == true
            };
        }

        private static bool IsSameEnabledWatch(
            ImportListDefinition definition,
            string providerId,
            string mediaType,
            bool includeExtras,
            SeriesWatchRequestResource request)
        {
            if (definition?.EnableAutomaticAdd != true ||
                definition.ShouldMonitor != ImportListMonitorType.SpecificBook ||
                !definition.ShouldMonitorExisting ||
                definition.ShouldSearch != request.SearchForMissing ||
                definition.MonitorNewItems != NewItemMonitorTypes.None ||
                !definition.RootFolderPath.PathEquals(request.RootFolder) ||
                definition.QualityProfileId != request.QualityProfileId ||
                definition.MetadataProfileId != request.MetadataProfileId ||
                definition.Settings is not SeriesWatchImportListSettings settings)
            {
                return false;
            }

            return string.Equals(settings.ProviderId, providerId, StringComparison.OrdinalIgnoreCase) &&
                   string.Equals(settings.MediaType, mediaType, StringComparison.OrdinalIgnoreCase) &&
                   settings.IncludeExtras == includeExtras &&
                   settings.MonitorAudiobooks == (mediaType == "audiobook") &&
                   settings.MonitorEbooks == (mediaType == "ebook") &&
                   PathsMatch(settings.AudiobookRootFolderPath, mediaType == "audiobook" ? request.RootFolder : null) &&
                   PathsMatch(settings.EbookRootFolderPath, mediaType == "ebook" ? request.RootFolder : null) &&
                   settings.AudiobookQualityProfileId == (mediaType == "audiobook" ? request.QualityProfileId : 0) &&
                   settings.EbookQualityProfileId == (mediaType == "ebook" ? request.QualityProfileId : 0) &&
                   settings.AudiobookMetadataProfileId == (mediaType == "audiobook" ? request.MetadataProfileId : 0) &&
                   settings.EbookMetadataProfileId == (mediaType == "ebook" ? request.MetadataProfileId : 0);
        }

        private static bool PathsMatch(string left, string right)
        {
            return left.IsNullOrWhiteSpace() && right.IsNullOrWhiteSpace() ||
                   left.IsNotNullOrWhiteSpace() && right.IsNotNullOrWhiteSpace() && left.PathEquals(right);
        }

        private string ValidateEnabledRequest(SeriesWatchRequestResource request, string mediaType)
        {
            if (request.RootFolder.IsNullOrWhiteSpace() ||
                request.RootFolder.Length > 1024 ||
                request.QualityProfileId <= 0 ||
                request.MetadataProfileId <= 0)
            {
                return "A root folder and positive quality and metadata profile IDs are required";
            }

            var rootFolder = _rootFolderService.All()
                .SingleOrDefault(folder => folder.Path.PathEquals(request.RootFolder));
            if (rootFolder == null)
            {
                return "The selected root folder does not exist";
            }

            if ((mediaType == "audiobook" && rootFolder.FolderType == FolderType.Ebook) ||
                (mediaType == "ebook" && rootFolder.FolderType == FolderType.Audiobook))
            {
                return "The selected root folder does not support this media type";
            }

            var qualityType = mediaType == "audiobook" ? ProfileType.Audiobook : ProfileType.Ebook;
            if (!_qualityProfileService.GetByType(qualityType).Any(profile => profile.Id == request.QualityProfileId))
            {
                return "The selected quality profile does not support this media type";
            }

            var metadataType = mediaType == "audiobook" ? MetadataProfileType.Audiobook : MetadataProfileType.Ebook;
            if (!_metadataProfileService.All().Any(profile => profile.Id == request.MetadataProfileId &&
                                                              (profile.ProfileType == MetadataProfileType.General || profile.ProfileType == metadataType)))
            {
                return "The selected metadata profile does not support this media type";
            }

            return null;
        }

        internal static bool TryNormalizeProviderId(string value, out string normalized, out string provider)
        {
            normalized = null;
            provider = null;
            var parts = value?.Trim().Split(':');
            if (parts?.Length != 2 ||
                !(parts[0].Equals("hc", StringComparison.OrdinalIgnoreCase) || parts[0].Equals("gr", StringComparison.OrdinalIgnoreCase)) ||
                !int.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out var id) ||
                id <= 0)
            {
                return false;
            }

            provider = parts[0].ToLowerInvariant();
            normalized = $"{provider}:{id}";
            return true;
        }

        internal static bool TryNormalizeMediaType(string value, out string normalized)
        {
            if (string.Equals(value, "ebook", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(value, "audiobook", StringComparison.OrdinalIgnoreCase))
            {
                normalized = value.ToLowerInvariant();
                return true;
            }

            normalized = null;
            return false;
        }
    }

    public class SeriesWatchRequestResource
    {
        public bool Enabled { get; set; }
        public bool IncludeExtras { get; set; }
        public string RootFolder { get; set; }
        public int QualityProfileId { get; set; }
        public int MetadataProfileId { get; set; }
        public bool SearchForMissing { get; set; }
        public string ProviderId { get; set; }
        public string MediaType { get; set; }
    }

    public class SeriesWatchResponseResource
    {
        public bool Enabled { get; set; }
        public int? WatchId { get; set; }
        public bool IncludeExtras { get; set; }
    }
}
