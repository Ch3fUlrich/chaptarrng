using Chaptarr.Http;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Core.Configuration;

namespace Chaptarr.Api.V1.Config
{
    [V1ApiController("config/wantedversions")]
    public class WantedVersionsConfigController : ConfigController<WantedVersionsConfigResource>
    {
        public WantedVersionsConfigController(IConfigService configService)
            : base(configService)
        {
        }

        [ProducesResponseType(typeof(WantedVersionsConfigResource), StatusCodes.Status202Accepted)]
        public override ActionResult<WantedVersionsConfigResource> SaveConfig([FromBody] WantedVersionsConfigResource resource)
        {
            return base.SaveConfig(resource);
        }

        protected override WantedVersionsConfigResource ToResource(IConfigService model)
        {
            return WantedVersionsConfigResourceMapper.ToResource(model);
        }
    }
}
