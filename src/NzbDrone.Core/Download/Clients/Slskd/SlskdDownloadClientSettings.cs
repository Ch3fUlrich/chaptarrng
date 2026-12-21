using FluentValidation;
using NzbDrone.Core.Annotations;
using NzbDrone.Core.Soulseek;
using NzbDrone.Core.ThingiProvider;
using NzbDrone.Core.Validation;
using NzbDrone.Core.Validation.Paths;

namespace NzbDrone.Core.Download.Clients.Slskd
{
    public class SlskdDownloadClientSettingsValidator : AbstractValidator<SlskdDownloadClientSettings>
    {
        public SlskdDownloadClientSettingsValidator()
        {
            SlskdConnection.ValidateBaseUrl(RuleFor(c => c.BaseUrl));

            RuleFor(c => c.DownloadDirectory).IsValidPath();
        }
    }

    public class SlskdDownloadClientSettings : IProviderConfig
    {
        private static readonly SlskdDownloadClientSettingsValidator Validator = new();

        [FieldDefinition(0, Label = "provider.field.slskdUrl", HelpText = "provider.field.slskdUrlHelp")]
        public string BaseUrl { get; set; }

        [FieldDefinition(1, Label = "ApiKey", Type = FieldType.Password, Privacy = PrivacyLevel.ApiKey, HelpText = "provider.field.slskdApiKeyHelp")]
        public string ApiKey { get; set; }

        [FieldDefinition(2, Label = "DownloadClientDelugeSettingsDirectory", Type = FieldType.Path, HelpText = "provider.field.slskdDownloadDirectoryHelp")]
        public string DownloadDirectory { get; set; }

        public NzbDroneValidationResult Validate()
        {
            return new NzbDroneValidationResult(Validator.Validate(this));
        }
    }
}
