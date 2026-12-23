using System.Collections.Generic;
using FluentValidation;
using NzbDrone.Core.Annotations;
using NzbDrone.Core.ImportLists.Goodreads;
using NzbDrone.Core.Validation;

namespace NzbDrone.Core.ImportLists.SeriesWatch
{
    public class SeriesWatchImportListSettingsValidator : AbstractValidator<SeriesWatchImportListSettings>
    {
        public SeriesWatchImportListSettingsValidator()
        {
            RuleFor(c => c.ProviderId).NotEmpty();
            RuleFor(c => c.MediaType).Must(value => value == "ebook" || value == "audiobook");
            RuleFor(c => c).Must(c => c.MonitorAudiobooks != c.MonitorEbooks);
            RuleFor(c => c.ImportLimit).GreaterThanOrEqualTo(0);
        }
    }

    /// <summary>
    /// Persisted settings for a SeerrNG-owned series watch. The dual-format
    /// contract lets the existing import-list sync path keep each watch scoped
    /// to exactly one media format.
    /// </summary>
    public class SeriesWatchImportListSettings : IGoodreadsDualMediaImportListSettings
    {
        private static readonly SeriesWatchImportListSettingsValidator Validator = new();

        public string BaseUrl { get; set; } = string.Empty;
        public string ProviderId { get; set; } = string.Empty;
        public string MediaType { get; set; } = "ebook";
        public bool IncludeExtras { get; set; }
        public bool MonitorAudiobooks { get; set; }
        public bool MonitorEbooks { get; set; }
        public int ImportLimit { get; set; }
        public int AudiobookQualityProfileId { get; set; }
        public int EbookQualityProfileId { get; set; }
        public int AudiobookMetadataProfileId { get; set; }
        public int EbookMetadataProfileId { get; set; }
        public string AudiobookRootFolderPath { get; set; }
        public string EbookRootFolderPath { get; set; }
        public List<int> AudiobookTags { get; set; } = new();
        public List<int> EbookTags { get; set; } = new();

        public NzbDroneValidationResult Validate()
        {
            return new NzbDroneValidationResult(Validator.Validate(this));
        }
    }
}
