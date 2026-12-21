using System.IO;
using System.Text;
using System.Threading.Tasks;
using Chaptarr.Http.Authentication;
using Microsoft.AspNetCore.Http;
using NUnit.Framework;

namespace Chaptarr.Core.Test.Authentication
{
    [TestFixture]
    public class SeerrApiKeyAccessPolicyFixture
    {
        [Test]
        public async Task should_allow_bounded_local_book_search_for_seerr_service_key()
        {
            var context = CreateLibrarySearchContext("?term=Winteraustern&limit=50&mediaType=ebook");

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.True);
        }

        [TestCase("?term=Winteraustern&limit=0&mediaType=ebook")]
        [TestCase("?term=Winteraustern&limit=51&mediaType=ebook")]
        [TestCase("?term=Winteraustern&mediaType=both")]
        [TestCase("?term=Winteraustern&unexpected=1")]
        [TestCase("?term=Winteraustern&term=Another%20Book")]
        [TestCase("?limit=50&mediaType=ebook")]
        [TestCase("?term=%20%20&limit=50")]
        public async Task should_reject_invalid_local_book_search_parameters(string query)
        {
            var context = CreateLibrarySearchContext(query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        [Test]
        public async Task should_reject_local_book_search_terms_over_256_characters()
        {
            var context = CreateLibrarySearchContext("?term=" + new string('a', 257));

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        [Test]
        public async Task should_allow_series_watch_capabilities_without_query_parameters()
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/series/watch/capabilities";

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.True);
        }

        [TestCase("?mediaType=ebook")]
        [TestCase("?mediaType=audiobook")]
        public async Task should_allow_series_watch_capabilities_with_one_supported_media_type(string query)
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/series/watch/capabilities";
            context.Request.QueryString = new QueryString(query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.True);
        }

        [TestCase("?mediaType=both")]
        [TestCase("?mediaType=ebook&mediaType=audiobook")]
        [TestCase("?mediaType=ebook&unexpected=1")]
        public async Task should_reject_invalid_series_watch_capability_queries(string query)
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/series/watch/capabilities";
            context.Request.QueryString = new QueryString(query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        [TestCase("?providerId=hc%3A123&mediaType=ebook")]
        [TestCase("?providerId=gr%3A456&mediaType=audiobook")]
        public async Task should_allow_exact_series_watch_status_queries(string query)
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/series/watch";
            context.Request.QueryString = new QueryString(query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.True);
        }

        [TestCase("?providerId=hc%3A0&mediaType=ebook")]
        [TestCase("?providerId=gr%3A123&mediaType=both")]
        [TestCase("?providerId=hc%3A123&mediaType=ebook&extra=1")]
        [TestCase("?providerId=hc%3A123&mediaType=ebook&mediaType=audiobook")]
        public async Task should_reject_invalid_series_watch_status_queries(string query)
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/series/watch";
            context.Request.QueryString = new QueryString(query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        [TestCase("")]
        [TestCase("?mediaType=ebook")]
        public async Task should_allow_bounded_series_watch_mutations(string query)
        {
            var context = CreateSeriesWatchPutContext("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":1,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"hc:123\",\"mediaType\":\"ebook\"}", query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.True);
        }

        [TestCase("?mediaType=audiobook")]
        [TestCase("?mediaType=both")]
        [TestCase("?mediaType=ebook&mediaType=ebook")]
        [TestCase("?mediaType=ebook&unexpected=1")]
        public async Task should_reject_series_watch_mutations_with_conflicting_query_parameters(string query)
        {
            var context = CreateSeriesWatchPutContext("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":1,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"hc:123\",\"mediaType\":\"ebook\"}", query);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        [TestCase("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":1,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"hc:123\",\"mediaType\":\"ebook\",\"unexpected\":true}")]
        [TestCase("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":1,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"lc:123\",\"mediaType\":\"ebook\"}")]
        [TestCase("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":1,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"gr:123\",\"mediaType\":\"both\"}")]
        [TestCase("{\"enabled\":true,\"includeExtras\":false,\"rootFolder\":\"/books\",\"qualityProfileId\":0,\"metadataProfileId\":2,\"searchForMissing\":false,\"providerId\":\"hc:123\",\"mediaType\":\"ebook\"}")]
        public async Task should_reject_unsafe_series_watch_mutations(string body)
        {
            var context = CreateSeriesWatchPutContext(body);

            Assert.That(await SeerrApiKeyAccessPolicy.IsAllowedAsync(context.Request), Is.False);
        }

        private static DefaultHttpContext CreateSeriesWatchPutContext(string body, string query = "")
        {
            var bytes = Encoding.UTF8.GetBytes(body);
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Put;
            context.Request.Path = "/api/v1/series/watch";
            context.Request.QueryString = new QueryString(query);
            context.Request.ContentType = "application/json";
            context.Request.ContentLength = bytes.Length;
            context.Request.Body = new MemoryStream(bytes);
            return context;
        }

        private static DefaultHttpContext CreateLibrarySearchContext(string query)
        {
            var context = new DefaultHttpContext();
            context.Request.Method = HttpMethods.Get;
            context.Request.Path = "/api/v1/library/search";
            context.Request.QueryString = new QueryString(query);
            return context;
        }
    }
}
