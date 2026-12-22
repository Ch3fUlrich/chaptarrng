using System.Linq;
using Chaptarr.Http;
using Chaptarr.Http.REST;
using FluentValidation;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Download;

namespace Chaptarr.Api.V1.Config
{
    [V1ApiController("config/shelfrouting")]
    [Produces("application/json")]
    public class AudiobookShelfRoutingConfigController : ConfigController<AudiobookShelfRoutingConfigResource>
    {
        public AudiobookShelfRoutingConfigController(IConfigService config)
            : base(config)
        {
            SharedValidator.RuleFor(resource => resource.AudiobookShelfRoutingMode).IsInEnum();
            SharedValidator.RuleFor(resource => resource.AudiobookShelfKidsGenrePattern)
                .Must(AudiobookShelfRouting.IsValidPattern).WithMessage("Must be a valid regular expression.");
            SharedValidator.RuleFor(resource => resource.AudiobookShelfKidsTitlePattern)
                .Must(AudiobookShelfRouting.IsValidPattern).WithMessage("Must be a valid regular expression.");
            SharedValidator.RuleFor(resource => resource.AudiobookShelfRootFolderIds)
                .Must(ids => string.IsNullOrWhiteSpace(ids) || ids.Split(',').All(id => int.TryParse(id, out var value) && value > 0))
                .WithMessage("Enter comma-separated positive root folder IDs.");
        }

        [Consumes("application/json")]
        [ProducesResponseType(typeof(AudiobookShelfRoutingConfigResource), StatusCodes.Status202Accepted)]
        public override ActionResult<AudiobookShelfRoutingConfigResource> SaveConfig([FromBody] AudiobookShelfRoutingConfigResource resource)
        {
            return base.SaveConfig(resource);
        }

        protected override AudiobookShelfRoutingConfigResource ToResource(IConfigService config) => new()
        {
            AudiobookShelfRoutingMode = config.AudiobookShelfRoutingMode,
            AudiobookShelfGermanTag = config.AudiobookShelfGermanTag,
            AudiobookShelfKidsTag = config.AudiobookShelfKidsTag,
            AudiobookShelfKidsGenrePattern = config.AudiobookShelfKidsGenrePattern,
            AudiobookShelfKidsTitlePattern = config.AudiobookShelfKidsTitlePattern,
            AudiobookShelfRootFolderIds = config.AudiobookShelfRootFolderIds
        };
    }

    public class AudiobookShelfRoutingConfigResource : RestResource
    {
        public AudiobookShelfRoutingMode AudiobookShelfRoutingMode { get; set; }
        public string AudiobookShelfGermanTag { get; set; }
        public string AudiobookShelfKidsTag { get; set; }
        public string AudiobookShelfKidsGenrePattern { get; set; }
        public string AudiobookShelfKidsTitlePattern { get; set; }
        public string AudiobookShelfRootFolderIds { get; set; }
    }
}
