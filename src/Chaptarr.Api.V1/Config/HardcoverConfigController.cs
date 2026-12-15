using System;
using System.Net;
using Chaptarr.Api.V1;
using Chaptarr.Http;
using Microsoft.AspNetCore.Mvc;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using NLog;
using NzbDrone.Common.Http;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.ImportLists.Hardcover.Library;

namespace Chaptarr.Api.V1.Config
{
    [V1ApiController("config/hardcover")]
    public class HardcoverConfigController : Controller
    {
        private readonly IConfigService _configService;
        private readonly IHttpClient _httpClient;
        private readonly IHardcoverIdentityService _identityService;
        private readonly Logger _logger;

        public HardcoverConfigController(IConfigService configService, IHttpClient httpClient, IHardcoverIdentityService identityService)
        {
            _configService = configService;
            _httpClient = httpClient;
            _identityService = identityService;
            _logger = LogManager.GetCurrentClassLogger();
        }

        [HttpGet]
        [ProducesResponseType(typeof(HardcoverConfigResource), 200)]
        public ActionResult<HardcoverConfigResource> GetConfig()
        {
            var environmentToken = Environment.GetEnvironmentVariable("HARDCOVER_AUTH");
            if (string.IsNullOrWhiteSpace(environmentToken))
            {
                environmentToken = Environment.GetEnvironmentVariable("HARDCOVER_API_KEY");
            }

            var token = string.IsNullOrWhiteSpace(environmentToken) ? _configService.HardcoverApiToken : environmentToken;
            var nativeEnvironmentEnabled =
                string.Equals(Environment.GetEnvironmentVariable("HARDCOVER"), "true", StringComparison.OrdinalIgnoreCase) &&
                !string.Equals(Environment.GetEnvironmentVariable("HARDCOVER_NATIVE"), "false", StringComparison.OrdinalIgnoreCase);
            var enabled = _configService.HardcoverEnabled || nativeEnvironmentEnabled;
            var hasToken = !string.IsNullOrEmpty(token);
            var username = _configService.HardcoverUsername ?? "";
            var avatarUrl = _configService.HardcoverUserImageUrl ?? "";

            // Only backfill pre-profile installations. Empty saved fields are valid for
            // catalog-only tokens and must not trigger a request on every settings read.
            if (enabled && hasToken && string.IsNullOrWhiteSpace(environmentToken) &&
                ((username.Length == 0 && !_configService.IsDefined(nameof(IConfigService.HardcoverUsername))) ||
                 (avatarUrl.Length == 0 && !_configService.IsDefined(nameof(IConfigService.HardcoverUserImageUrl)))) &&
                _identityService.TryGetIdentity(null, token, out var identity))
            {
                username = identity.Username;
                avatarUrl = identity.AvatarUrl ?? "";
                _configService.HardcoverUsername = username;
                _configService.HardcoverUserImageUrl = avatarUrl;
            }

            return Ok(new HardcoverConfigResource
            {
                Enabled = enabled,
                HasToken = hasToken,
                Username = username,
                AvatarUrl = avatarUrl
            });
        }

        [HttpPost]
        [ProducesResponseType(typeof(ApiSuccessResource), 200)]
        [ProducesResponseType(typeof(ApiErrorResource), 400)]
        [ProducesResponseType(typeof(ApiErrorResource), 500)]
        [ProducesResponseType(typeof(ApiErrorResource), 503)]
        public ActionResult<ApiSuccessResource> SaveToken([FromBody] HardcoverTokenRequest request)
        {
            try
            {
                var token = NormalizeHardcoverToken(request?.Token);
                if (string.IsNullOrWhiteSpace(token))
                {
                    return BadRequest(new ApiErrorResource { Error = "API token is required" });
                }

                var failure = ValidateCatalogAccess(token);
                if (failure != null)
                {
                    return failure;
                }

                // Profile access is a separate, optional scope. Never display the old
                // account's identity when replacing its token with a catalog-only one.
                _identityService.TryGetIdentity(null, token, out var identity);
                _configService.HardcoverApiToken = token;
                _configService.HardcoverUsername = identity?.Username ?? "";
                _configService.HardcoverUserImageUrl = identity?.AvatarUrl ?? "";
                _configService.HardcoverEnabled = true;

                _logger.Info("Hardcover API token configured successfully");

                return Ok(new ApiSuccessResource { Success = true });
            }
            catch (Exception ex)
            {
                _logger.Error(ex, "Failed to save Hardcover API token");
                return StatusCode(500, new ApiErrorResource { Error = "Failed to save API token. Please try again." });
            }
        }

        [HttpDelete]
        [ProducesResponseType(typeof(ApiSuccessResource), 200)]
        [ProducesResponseType(typeof(ApiErrorResource), 500)]
        public ActionResult<ApiSuccessResource> ClearToken()
        {
            try
            {
                _configService.HardcoverApiToken = "";
                _configService.HardcoverUsername = "";
                _configService.HardcoverUserImageUrl = "";
                _configService.HardcoverEnabled = false;

                _logger.Info("Hardcover API token cleared");

                return Ok(new ApiSuccessResource { Success = true });
            }
            catch (Exception ex)
            {
                _logger.Error(ex, "Failed to clear Hardcover API token");
                return StatusCode(500, new ApiErrorResource { Error = "Failed to clear API token" });
            }
        }

        private ObjectResult ValidateCatalogAccess(string token)
        {
            const string unavailable = "Unable to verify Hardcover catalog access. Please try again later.";
            const string rejected = "Hardcover rejected the API token. Please verify it and try again.";
            const string denied = "Hardcover denied catalog access. Check that the token allows read:catalog:data.";

            try
            {
                var request = new HttpRequestBuilder("https://api.hardcover.app/v1/graphql")
                    .Post()
                    .Accept(HttpAccept.Json)
                    .SetHeader("Content-Type", "application/json")
                    .SetHeader("User-Agent", "ChaptarrNG (Hardcover metadata)")
                    .SetHeader("Authorization", $"Bearer {token}")
                    .Build();

                request.SuppressHttpError = true;
                request.LogHttpError = false;
                request.LogRequest = false;
                request.AllowAutoRedirect = false;
                request.RequestTimeout = TimeSpan.FromSeconds(8);
                request.SetContent(JsonConvert.SerializeObject(new { query = "query CheckCatalog { books(limit: 1) { id } }" }));

                var response = _httpClient.Execute(request);
                if (response.StatusCode == HttpStatusCode.Unauthorized)
                {
                    return BadRequest(new ApiErrorResource { Error = rejected });
                }

                if (response.StatusCode == HttpStatusCode.Forbidden && !string.IsNullOrWhiteSpace(response.Content) &&
                    (string)JObject.Parse(response.Content)["error"] == "insufficient_scope")
                {
                    return BadRequest(new ApiErrorResource { Error = denied });
                }

                if (response.StatusCode == HttpStatusCode.OK && !string.IsNullOrWhiteSpace(response.Content))
                {
                    var result = JObject.Parse(response.Content);
                    if ((result["errors"] == null || result["errors"] is JArray { Count: 0 }) &&
                        result["data"] is JObject data && data["books"] is JArray { Count: > 0 } books &&
                        books[0] is JObject book && book["id"]?.Type == JTokenType.Integer)
                    {
                        return null;
                    }
                }

                _logger.Debug("Hardcover catalog verification failed with status {0}", response.StatusCode);
            }
            catch (Exception ex)
            {
                _logger.Debug("Hardcover catalog verification failed ({0})", ex.GetType().Name);
            }

            return StatusCode((int)HttpStatusCode.ServiceUnavailable, new ApiErrorResource { Error = unavailable });
        }

        private static string NormalizeHardcoverToken(string token)
        {
            var normalized = token?.Trim() ?? string.Empty;
            const string authorizationPrefix = "Authorization:";
            if (normalized.StartsWith(authorizationPrefix, StringComparison.OrdinalIgnoreCase))
            {
                normalized = normalized.Substring(authorizationPrefix.Length).Trim();
            }

            const string bearerPrefix = "Bearer ";
            if (normalized.StartsWith(bearerPrefix, StringComparison.OrdinalIgnoreCase))
            {
                normalized = normalized.Substring(bearerPrefix.Length).Trim();
            }

            return normalized;
        }
    }

    public class HardcoverTokenRequest
    {
        public string Token { get; set; }
    }
}
