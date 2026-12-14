using System.Reflection;
using System.Threading.Tasks;
using Chaptarr.Http.Middleware;
using Microsoft.AspNetCore.Http;
using NUnit.Framework;
using NzbDrone.Common.EnvironmentInfo;

namespace Chaptarr.Core.Test.Http
{
    [TestFixture]
    public class CacheHeaderMiddlewareFixture
    {
        private sealed class ResourceCacheSpecification : ICacheableSpecification
        {
            private static readonly MethodInfo ResourcePolicy = typeof(CacheableSpecification)
                .GetMethod("IsCacheableResource", BindingFlags.NonPublic | BindingFlags.Static);

            public bool IsCacheable(HttpRequest request) => (bool)ResourcePolicy.Invoke(null, new object[] { request });
        }

        [TestCase("/MediaCover/12/poster.jpg", "?v=abc", true)]
        [TestCase("/mediacover/Books/31/cover.jpg", "?lastWrite=1234", true)]
        [TestCase("/MediaCover/12/poster-abcdef.jpg", "", false)]
        [TestCase("/MediaCover/12/poster.jpg", "?v=%20", false)]
        [TestCase("/MediaCoverProxy/hash/author.jpg", "?v=abc", false)]
        [TestCase("/Content/styles.css", "?v=abc", false)]
        public void only_versioned_covers_use_the_private_browser_cache(string path, string query, bool expected)
        {
            var context = new DefaultHttpContext();
            context.Request.Path = path;
            context.Request.QueryString = new QueryString(query);
            context.Response.ContentType = "image/jpeg";

            var middleware = new CacheHeaderMiddleware(_ => Task.CompletedTask, new ResourceCacheSpecification());
            middleware.ApplyCacheHeaders(context);

            Assert.That(context.Response.Headers.CacheControl.ToString(), Is.EqualTo(expected
                ? "private, max-age=31536000"
                : "no-cache, no-store, must-revalidate"));
        }

        [Test]
        public async Task conditional_cover_requests_should_still_check_that_the_image_exists()
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/MediaCover/12/poster.jpg";
            context.Request.QueryString = new QueryString("?v=abc");
            context.Request.Headers.IfModifiedSince = "Sat, 07 Nov 2026 00:00:00 GMT";
            var policy = new ResourceCacheSpecification();
            var conditional = new IfModifiedMiddleware(ctx =>
            {
                ctx.Response.StatusCode = StatusCodes.Status404NotFound;
                return Task.CompletedTask;
            }, policy);

            await conditional.InvokeAsync(context);
            new CacheHeaderMiddleware(_ => Task.CompletedTask, policy).ApplyCacheHeaders(context);

            Assert.That(context.Response.StatusCode, Is.EqualTo(StatusCodes.Status404NotFound));
            Assert.That(context.Response.Headers.CacheControl.ToString(), Is.EqualTo("no-cache, no-store, must-revalidate"));
        }

        [Test]
        public void versioned_cover_caching_follows_the_production_gate()
        {
            var context = new DefaultHttpContext();
            context.Request.Path = "/MediaCover/12/poster.jpg";
            context.Request.QueryString = new QueryString("?v=abc");

            Assert.That(new CacheableSpecification().IsCacheable(context.Request), Is.EqualTo(RuntimeInfo.IsProduction));
        }

        private sealed class NeverCacheSpecification : ICacheableSpecification
        {
            public bool IsCacheable(HttpRequest request) => false;
        }

        [Test]
        public void should_preserve_an_explicit_private_cache_policy_for_non_api_images()
        {
            var middleware = new CacheHeaderMiddleware(_ => System.Threading.Tasks.Task.CompletedTask, new NeverCacheSpecification());
            var context = new DefaultHttpContext();
            context.Request.Path = "/MediaCoverProxy/hash/author.jpg";
            context.Response.ContentType = "image/jpeg";
            context.Response.Headers.CacheControl = "private, max-age=86400";

            middleware.ApplyCacheHeaders(context);

            Assert.That(context.Response.Headers.CacheControl.ToString(), Is.EqualTo("private, max-age=86400"));
        }

        [Test]
        public void api_responses_should_remain_no_store_even_if_the_endpoint_sets_a_cache_header()
        {
            var middleware = new CacheHeaderMiddleware(_ => System.Threading.Tasks.Task.CompletedTask, new NeverCacheSpecification());
            var context = new DefaultHttpContext();
            context.Request.Path = "/api/v1/author";
            context.Response.ContentType = "application/json";
            context.Response.Headers.CacheControl = "public, max-age=86400";

            middleware.ApplyCacheHeaders(context);

            Assert.That(context.Response.Headers.CacheControl.ToString(), Is.EqualTo("no-store"));
        }
    }
}
