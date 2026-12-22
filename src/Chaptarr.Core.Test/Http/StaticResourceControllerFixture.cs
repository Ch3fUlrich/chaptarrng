using System;
using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Threading.Tasks;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Authorization.Policy;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Moq;
using NLog;
using NUnit.Framework;
using Chaptarr.Http.Authentication;
using Chaptarr.Http.Frontend;
using Chaptarr.Http.Frontend.Mappers;
using NzbDrone.Common.Options;
using NzbDrone.Core.Authentication;
using NzbDrone.Core.Configuration;
using NzbDrone.Http.Authentication;

namespace Chaptarr.Core.Test.Http
{
    [TestFixture]
    public class StaticResourceControllerFixture
    {
        public enum CoverRequest
        {
            TrustedLocal,
            RemoteAnonymous,
            LocalWithRequiredAuthentication,
            ApiKeyHeader,
            ApiKeyQuery,
            SeerrKeyHeader,
            SeerrKeyQuery
        }

        private sealed class StubMapper : IMapHttpRequestsToDisk
        {
            public Func<string, bool> CanHandleFunc { get; init; } = _ => false;
            public Func<string, IActionResult> GetResponseFunc { get; init; }
            public int GetResponseCalls { get; private set; }

            public string Map(string resourceUrl) => resourceUrl;

            public bool CanHandle(string resourceUrl) => CanHandleFunc(resourceUrl);

            public IActionResult GetResponse(string resourceUrl)
            {
                GetResponseCalls++;
                return GetResponseFunc?.Invoke(resourceUrl);
            }
        }

        [Test]
        public void controller_should_allow_cookie_redirects_for_static_ui_routes()
        {
            var attributes = typeof(StaticResourceController)
                .GetCustomAttributes(typeof(AllowCookieRedirectAttribute), inherit: true);

            Assert.That(attributes, Has.Length.EqualTo(1));
        }

        [Test]
        public void index_routes_should_keep_api_and_feed_exclusions_anchored_to_path_segments()
        {
            var indexTemplates = typeof(StaticResourceController)
                .GetMethod(nameof(StaticResourceController.Index))
                .GetCustomAttributes(typeof(HttpGetAttribute), inherit: false)
                .Cast<HttpGetAttribute>()
                .Select(attribute => attribute.Template)
                .ToArray();

            var contentTemplate = (HttpGetAttribute)typeof(StaticResourceController)
                .GetMethod(nameof(StaticResourceController.IndexContent))
                .GetCustomAttributes(typeof(HttpGetAttribute), inherit: false)
                .Single();

            Assert.That(indexTemplates, Does.Contain("/{**path:regex(^(?!(api|feed)(/|$)).*)}"));
            Assert.That(contentTemplate.Template, Is.EqualTo("content/{**path:regex(^(?!api(/|$)).*)}"));
        }

        [Test]
        public void should_use_first_matching_mapper_and_disable_cache_for_html_with_charset()
        {
            var first = new StubMapper
            {
                CanHandleFunc = path => string.Equals(path, "/Content/app/index.html", StringComparison.Ordinal),
                GetResponseFunc = _ => new FileContentResult(new byte[] { 1, 2, 3 }, "text/html; charset=utf-8")
            };

            var second = new StubMapper
            {
                CanHandleFunc = path => string.Equals(path, "/Content/app/index.html", StringComparison.Ordinal),
                GetResponseFunc = _ => new FileContentResult(new byte[] { 4, 5, 6 }, "text/plain")
            };

            var controller = CreateController(first, second);

            var result = controller.IndexContent("app/index.html");

            Assert.That(result, Is.TypeOf<FileContentResult>());
            Assert.That(((FileContentResult)result).ContentType, Is.EqualTo("text/html; charset=utf-8"));
            Assert.That(first.GetResponseCalls, Is.EqualTo(1));
            Assert.That(second.GetResponseCalls, Is.EqualTo(0));
            Assert.That(controller.Response.Headers["Cache-Control"].ToString(), Is.EqualTo("no-cache, no-store, must-revalidate"));
            Assert.That(controller.Response.Headers["Pragma"].ToString(), Is.EqualTo("no-cache"));
            Assert.That(controller.Response.Headers["Expires"].ToString(), Is.EqualTo("0"));
        }

        [Test]
        public void should_return_not_found_when_mapper_returns_null_response()
        {
            var mapper = new StubMapper
            {
                CanHandleFunc = _ => true,
                GetResponseFunc = _ => null
            };

            var controller = CreateController(mapper);

            var result = controller.Index("missing.js");

            Assert.That(result, Is.TypeOf<NotFoundResult>());
        }

        [TestCase(false, "/MediaCover/21/poster.jpg")]
        [TestCase(true, "/MediaCover/Books/21/poster.jpg")]
        public void cached_covers_should_use_the_existing_mapper(bool book, string expectedPath)
        {
            var mapper = new StubMapper
            {
                CanHandleFunc = path => path == expectedPath,
                GetResponseFunc = _ => new FileContentResult(new byte[] { 1 }, "image/jpeg")
            };
            var controller = CreateController(mapper);

            var result = book ? controller.BookCover(21, "poster.jpg") : controller.AuthorCover(21, "poster.jpg");

            Assert.That(result, Is.TypeOf<FileContentResult>());
            Assert.That(mapper.GetResponseCalls, Is.EqualTo(1));
        }

        [Test]
        public async Task cached_cover_routes_should_apply_trusted_local_and_api_key_authorization(
            [Values("MediaCover/{authorId:int}/{filename}", "MediaCover/author/{authorId:int}/{filename}",
                "MediaCover/Books/{bookId:int}/{filename}", "MediaCover/book/{bookId:int}/{filename}")] string route,
            [Values] CoverRequest request)
        {
            const string apiKey = "fixture-api-key";
            const string seerrKey = "fixture-seerr-key";
            var config = new Mock<IConfigFileProvider>();
            config.SetupGet(c => c.AuthenticationMethod).Returns(AuthenticationType.Forms);
            config.SetupGet(c => c.AuthenticationRequired).Returns(request == CoverRequest.LocalWithRequiredAuthentication
                ? AuthenticationRequiredType.Enabled : AuthenticationRequiredType.DisabledForLocalAddresses);
            config.SetupGet(c => c.InstanceName).Returns("Cover Fixture");
            config.SetupGet(c => c.ApiKey).Returns(apiKey);
            config.SetupGet(c => c.SeerrApiKey).Returns(seerrKey);

            var builder = WebApplication.CreateSlimBuilder();
            builder.Services.AddControllers().AddApplicationPart(typeof(StaticResourceController).Assembly);
            builder.Services.AddSingleton(config.Object);
            builder.Services.AddAuthorization();
            builder.Services.AddSingleton<IAuthorizationPolicyProvider, UiAuthorizationPolicyProvider>();
            builder.Services.AddSingleton<IAuthorizationHandler, UiAuthorizationHandler>();
            builder.Services.AddAppAuthentication();
            var setup = new Mock<IInitialSetupTokenService>();
            setup.SetupGet(service => service.IsRequired).Returns(false);
            builder.Services.AddSingleton(setup.Object);
            builder.Services.Configure<AuthOptions>(options => options.AllowApiKeyQuery = true);

            await using var app = builder.Build();
            app.MapControllers();
            var endpoint = ((IEndpointRouteBuilder)app).DataSources.SelectMany(source => source.Endpoints)
                .OfType<RouteEndpoint>().Single(candidate => candidate.RoutePattern.RawText == route);

            using var scope = app.Services.CreateScope();
            var context = new DefaultHttpContext { RequestServices = scope.ServiceProvider };
            context.SetEndpoint(endpoint);
            context.Connection.RemoteIpAddress = request is CoverRequest.TrustedLocal or CoverRequest.LocalWithRequiredAuthentication
                ? IPAddress.Loopback : IPAddress.Parse("203.0.113.9");
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/" + route.Replace("{authorId:int}", "21").Replace("{bookId:int}", "21")
                .Replace("{filename}", "poster-250.jpg");

            switch (request)
            {
                case CoverRequest.ApiKeyHeader:
                case CoverRequest.SeerrKeyHeader:
                    context.Request.Headers["X-Api-Key"] = request == CoverRequest.ApiKeyHeader ? apiKey : seerrKey;
                    break;
                case CoverRequest.ApiKeyQuery:
                case CoverRequest.SeerrKeyQuery:
                    context.Request.QueryString = QueryString.Create("apikey", request == CoverRequest.ApiKeyQuery ? apiKey : seerrKey);
                    break;
            }

            var provider = scope.ServiceProvider.GetRequiredService<IAuthorizationPolicyProvider>();
            var policy = await AuthorizationPolicy.CombineAsync(provider, endpoint.Metadata.GetOrderedMetadata<IAuthorizeData>());
            var evaluator = scope.ServiceProvider.GetRequiredService<IPolicyEvaluator>();
            var authentication = await evaluator.AuthenticateAsync(policy, context);
            var result = await evaluator.AuthorizeAsync(policy, authentication, context, context);

            var shouldChallenge = request is CoverRequest.RemoteAnonymous or CoverRequest.LocalWithRequiredAuthentication;
            Assert.That(result.Succeeded, Is.EqualTo(!shouldChallenge));
            Assert.That(result.Challenged, Is.EqualTo(shouldChallenge));
        }

        [TestCase(0, "poster.jpg")]
        [TestCase(21, "../config.xml")]
        [TestCase(21, "..\\poster.jpg")]
        [TestCase(21, "config.xml")]
        [TestCase(21, "poster.jpg?path=config.xml")]
        public void cached_cover_routes_should_reject_unsafe_or_non_image_paths(int id, string filename)
        {
            var mapper = new StubMapper { CanHandleFunc = _ => true };
            var controller = CreateController(mapper);

            Assert.That(controller.AuthorCover(id, filename), Is.TypeOf<NotFoundResult>());
            Assert.That(controller.BookCover(id, filename), Is.TypeOf<NotFoundResult>());
            Assert.That(mapper.GetResponseCalls, Is.Zero);
        }

        [Test]
        public void registered_proxy_cover_should_use_existing_image_mapper_and_ui_aware_api_authentication()
        {
            var hash = new string('a', 64);
            var expectedPath = "/MediaCoverProxy/" + hash + "/cover.jpg";
            var mapper = new StubMapper
            {
                CanHandleFunc = path => path == expectedPath,
                GetResponseFunc = _ => new FileContentResult(new byte[] { 1 }, "image/jpeg")
            };
            var controller = CreateController(mapper);
            Assert.That(controller.RegisteredProxyCover(hash, "cover.jpg"), Is.TypeOf<FileContentResult>());
            Assert.That(mapper.GetResponseCalls, Is.EqualTo(1));
            var method = typeof(StaticResourceController).GetMethod(nameof(StaticResourceController.RegisteredProxyCover));
            var auth = method.GetCustomAttributes(typeof(Microsoft.AspNetCore.Authorization.AuthorizeAttribute), false)
                .Cast<Microsoft.AspNetCore.Authorization.AuthorizeAttribute>().Single();
            Assert.That(auth.Policy, Is.EqualTo("MEDIA_COVER"));
            Assert.That(auth.AuthenticationSchemes, Is.Null);
        }

        [TestCase("short", "cover.jpg")]
        [TestCase("", "cover.jpg")]
        [TestCase(null, "cover.jpg")]
        [TestCase("gggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggg", "cover.jpg")]
        [TestCase("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "config.xml")]
        [TestCase("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "../cover.jpg")]
        [TestCase("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "cover.jpg?x=config.xml")]
        public void registered_proxy_cover_should_reject_unsafe_paths(string hash, string filename)
        {
            var mapper = new StubMapper { CanHandleFunc = _ => true };
            Assert.That(CreateController(mapper).RegisteredProxyCover(hash, filename), Is.TypeOf<NotFoundResult>());
            Assert.That(mapper.GetResponseCalls, Is.Zero);
        }

        private static StaticResourceController CreateController(params IMapHttpRequestsToDisk[] mappers)
        {
            var controller = new StaticResourceController(mappers, LogManager.GetCurrentClassLogger())
            {
                ControllerContext = new ControllerContext
                {
                    HttpContext = new DefaultHttpContext()
                }
            };

            return controller;
        }
    }
}
