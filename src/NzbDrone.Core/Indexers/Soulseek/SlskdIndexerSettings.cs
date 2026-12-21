using System;
using System.Collections.Generic;
using System.Linq;
using FluentValidation;
using NzbDrone.Core.Annotations;
using NzbDrone.Core.Languages;
using NzbDrone.Core.Soulseek;
using NzbDrone.Core.Validation;

namespace NzbDrone.Core.Indexers.Soulseek
{
    public class SlskdIndexerSettingsValidator : AbstractValidator<SlskdIndexerSettings>
    {
        public SlskdIndexerSettingsValidator()
        {
            SlskdConnection.ValidateBaseUrl(RuleFor(c => c.BaseUrl));
            RuleFor(c => c.Languages)
                .Must(value => new SlskdIndexerSettings { Languages = value }.LanguageNames().All(name => Language.All.Any(l => l != null && string.Equals(l.Name, name, StringComparison.OrdinalIgnoreCase))))
                .WithMessage("Enter known language names, such as German, English.")
                .WithState(_ => NzbDroneValidationState.ForMessage("server.message.slskdInvalidLanguages"));

            RuleFor(c => c.SearchTimeoutSeconds).InclusiveBetween(5, 120);
            RuleFor(c => c.MaximumResults).InclusiveBetween(1, 100);
            RuleFor(c => c.MinimumTitleMatchPercent).InclusiveBetween(1, 100);
            RuleFor(c => c.MaximumQueueLength).GreaterThanOrEqualTo(0);
            RuleFor(c => c.MinimumUploadSpeedKBps).GreaterThanOrEqualTo(0);
            RuleFor(c => c.MinimumAudiobookSizeMB).GreaterThanOrEqualTo(0);
        }
    }

    public class SlskdIndexerSettings : IIndexerSettings
    {
        private static readonly SlskdIndexerSettingsValidator Validator = new();

        public SlskdIndexerSettings()
        {
            SearchTimeoutSeconds = 15;
            MaximumResults = 15;
            MaximumQueueLength = 50;
            MinimumAudiobookSizeMB = 80;
            MinimumTitleMatchPercent = 50;
            RequireAuthorMatch = true;
            AllowUnknownLanguage = true;
        }

        [FieldDefinition(0, Label = "provider.field.slskdUrl", HelpText = "provider.field.slskdUrlHelp")]
        public string BaseUrl { get; set; }

        [FieldDefinition(1, Label = "ApiKey", Type = FieldType.Password, Privacy = PrivacyLevel.ApiKey, HelpText = "provider.field.slskdApiKeyHelp")]
        public string ApiKey { get; set; }

        [FieldDefinition(2, Type = FieldType.Number, Label = "provider.field.slskdSearchTimeout", Unit = "seconds", HelpText = "provider.field.slskdSearchTimeoutHelp", Advanced = true)]
        public int SearchTimeoutSeconds { get; set; }

        [FieldDefinition(3, Type = FieldType.Number, Label = "provider.field.slskdMaximumResults", HelpText = "provider.field.slskdMaximumResultsHelp", Advanced = true)]
        public int MaximumResults { get; set; }

        [FieldDefinition(4, Type = FieldType.Checkbox, Label = "provider.field.slskdFreeUploadSlot", HelpText = "provider.field.slskdFreeUploadSlotHelp")]
        public bool RequireFreeSlot { get; set; }

        [FieldDefinition(5, Type = FieldType.Number, Label = "provider.field.slskdMaximumQueueLength", HelpText = "provider.field.slskdMaximumQueueLengthHelp")]
        public int MaximumQueueLength { get; set; }

        [FieldDefinition(6, Type = FieldType.Number, Label = "provider.field.slskdMinimumUploadSpeed", Unit = "KB/s", HelpText = "provider.field.slskdMinimumUploadSpeedHelp")]
        public int MinimumUploadSpeedKBps { get; set; }

        [FieldDefinition(7, Type = FieldType.Number, Label = "provider.field.slskdMinimumAudiobookSize", Unit = "MB", HelpText = "provider.field.slskdMinimumAudiobookSizeHelp", Advanced = true)]
        public int MinimumAudiobookSizeMB { get; set; }

        [FieldDefinition(8, Type = FieldType.Number, Label = "provider.field.slskdMinimumTitleMatch", Unit = "%", HelpText = "provider.field.slskdMinimumTitleMatchHelp", Advanced = true)]
        public int MinimumTitleMatchPercent { get; set; }

        [FieldDefinition(9, Type = FieldType.Checkbox, Label = "provider.field.slskdRequireAuthorInPath", HelpText = "provider.field.slskdRequireAuthorInPathHelp", Advanced = true)]
        public bool RequireAuthorMatch { get; set; }

        [FieldDefinition(10, Label = "AllowedLanguages", HelpText = "provider.field.slskdLanguagesHelp", Advanced = true)]
        public string Languages { get; set; }

        [FieldDefinition(11, Type = FieldType.Checkbox, Label = "provider.field.slskdAllowUnknownLanguage", HelpText = "provider.field.slskdAllowUnknownLanguageHelp", Advanced = true)]
        public bool AllowUnknownLanguage { get; set; }

        // Soulseek files have no release date, so this has no effect and is not shown.
        public int? EarlyReleaseLimit { get; set; }

        public NzbDroneValidationResult Validate()
        {
            return new NzbDroneValidationResult(Validator.Validate(this));
        }

        public IReadOnlyList<string> LanguageNames()
        {
            return (Languages ?? string.Empty)
                .Split(new[] { ',', ';' }, StringSplitOptions.RemoveEmptyEntries)
                .Select(name => name.Trim())
                .Where(name => name.Length > 0)
                .ToList();
        }
    }
}
