using System;
using System.Net;
using FluentValidation;
using FluentValidation.Results;
using NzbDrone.Core.Validation;

namespace NzbDrone.Core.Soulseek
{
    public class SlskdConnection
    {
        public string BaseUrl { get; set; }
        public string ApiKey { get; set; }

        internal static IRuleBuilderOptions<T, string> ValidateBaseUrl<T>(IRuleBuilder<T, string> rule)
        {
            return rule.Must(url => Uri.TryCreate(url, UriKind.Absolute, out var uri) &&
                                    (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps) &&
                                    string.IsNullOrEmpty(uri.UserInfo) && string.IsNullOrEmpty(uri.Query) && string.IsNullOrEmpty(uri.Fragment))
                .WithMessage("The slskd URL must start with http:// or https:// and omit credentials, query strings and fragments.")
                .WithState(_ => NzbDroneValidationState.ForMessage("server.message.slskdInvalidUrl"));
        }

        internal static ValidationFailure ValidateServer(SlskdApplicationState state)
        {
            if (state?.Server == null)
            {
                return NzbDroneValidationFailure.ForMessage(nameof(BaseUrl), "Unable to read the slskd application state. Check the URL.", "server.message.slskdStateUnavailable");
            }

            return state.Server.IsLoggedIn ? null :
                NzbDroneValidationFailure.ForMessage(nameof(BaseUrl), $"slskd is reachable but not logged in to the Soulseek network (state: {state.Server.State}).", "server.message.slskdNotLoggedIn", new { value0 = state.Server.State });
        }

        internal static ValidationFailure ToValidationFailure(SlskdApiException exception)
        {
            var property = exception.StatusCode is (int)HttpStatusCode.Unauthorized or (int)HttpStatusCode.Forbidden ? nameof(ApiKey) : nameof(BaseUrl);
            return NzbDroneValidationFailure.ForMessage(property, $"slskd request failed: {exception.Message}", "server.message.slskdRequestFailed", new { value0 = exception.Message });
        }

        internal static ValidationFailure Unreachable(Exception exception)
        {
            return NzbDroneValidationFailure.ForMessage(nameof(BaseUrl), $"Unable to reach slskd: {exception.Message}", "server.message.slskdUnreachable", new { value0 = exception.Message });
        }
    }
}
