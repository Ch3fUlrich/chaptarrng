using System.Text.Json;
using Chaptarr.Http;
using Chaptarr.Http.Middleware;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using NzbDrone.Common.Serializer;
using NzbDrone.Core.Authentication;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Localization;

namespace Chaptarr.Api.V1.Localization
{
    [V1ApiController]
    public class LocalizationController : Controller
    {
        private readonly ILocalizationService _localizationService;
        private readonly JsonSerializerOptions _serializerSettings;

        private readonly IConfigService _configService;
        private readonly IInitialSetupTokenService _setupTokens;

        public LocalizationController(ILocalizationService localizationService, IConfigService configService, IInitialSetupTokenService setupTokens)
        {
            _configService = configService;
            _setupTokens = setupTokens;
            _localizationService = localizationService;
            _serializerSettings = STJson.GetSerializerSettings();
            _serializerSettings.DictionaryKeyPolicy = null;
            _serializerSettings.PropertyNamingPolicy = null;
        }

        [AllowAnonymous]
        [HttpGet]
        public string GetLocalizationDictionary()
        {
            var browserLanguage = _setupTokens.IsRequired && !_configService.IsDefined("UILanguage")
                ? _localizationService.MatchBrowserLanguage(Request.Headers.AcceptLanguage)
                : null;

            if (browserLanguage.HasValue)
            {
                return JsonSerializer.Serialize(
                    _localizationService.GetLocalizationDictionary(browserLanguage.Value).ToResource(_localizationService.GetLocale(browserLanguage.Value)),
                    _serializerSettings);
            }

            var dictionary = HttpContext?.GetReadarrFacadeContext()?.IsBookshelfCompatibility == true
                ? _localizationService.GetBookshelfLocalizationDictionary()
                : _localizationService.GetLocalizationDictionary();
            return JsonSerializer.Serialize(dictionary.ToResource(_localizationService.GetCurrentLocale()), _serializerSettings);
        }
    }
}
