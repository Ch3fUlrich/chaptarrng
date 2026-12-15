using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Http;
using System.Text;
using Chaptarr.Api.V1.Config;
using Microsoft.AspNetCore.Mvc;
using Moq;
using Newtonsoft.Json;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Http;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.ImportLists.Hardcover.Library;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    [NonParallelizable]
    public class HardcoverConfigControllerFixture
    {
        private static readonly string[] EnvironmentKeys = { "HARDCOVER_AUTH", "HARDCOVER_API_KEY", "HARDCOVER", "HARDCOVER_NATIVE" };

        private readonly Dictionary<string, string> _previousEnvironment = new();

        private static HardcoverConfigController CreateController(IConfigService config, IHttpClient client)
        {
            return new HardcoverConfigController(config, client, new HardcoverIdentityService(client, LogManager.GetCurrentClassLogger()));
        }

        [SetUp]
        public void ClearHardcoverEnvironment()
        {
            foreach (var key in EnvironmentKeys)
            {
                _previousEnvironment[key] = Environment.GetEnvironmentVariable(key);
                Environment.SetEnvironmentVariable(key, null);
            }
        }

        [TearDown]
        public void RestoreHardcoverEnvironment()
        {
            foreach (var pair in _previousEnvironment)
            {
                Environment.SetEnvironmentVariable(pair.Key, pair.Value);
            }
        }

        [Test]
        public void should_never_return_saved_hardcover_token()
        {
            const string token = "hardcover-secret";
            var config = new Mock<IConfigService>();
            config.SetupGet(value => value.HardcoverEnabled).Returns(true);
            config.SetupGet(value => value.HardcoverApiToken).Returns(token);
            config.SetupGet(value => value.HardcoverUsername).Returns("reader");
            config.SetupGet(value => value.HardcoverUserImageUrl).Returns("https://example.test/avatar.png");

            var controller = CreateController(config.Object, Mock.Of<IHttpClient>());
            var response = controller.GetConfig();
            var result = response.Result as OkObjectResult;

            Assert.That(result, Is.Not.Null);
            var resource = result.Value as HardcoverConfigResource;
            Assert.That(resource, Is.Not.Null);
            Assert.That(resource.HasToken, Is.True);
            Assert.That(resource.Username, Is.EqualTo("reader"));
            Assert.That(JsonConvert.SerializeObject(resource), Does.Not.Contain(token));
        }

        [Test]
        public void should_normalize_a_pasted_authorization_header_and_send_the_documented_bearer_header()
        {
            const string token = "hardcover-test-token";
            HttpRequest capturedRequest = null;
            var config = new Mock<IConfigService>();
            var httpClient = new Mock<IHttpClient>();
            httpClient.Setup(client => client.Execute(It.IsAny<HttpRequest>()))
                .Returns<HttpRequest>(request =>
                {
                    if (Encoding.UTF8.GetString(request.ContentData).Contains("books("))
                    {
                        capturedRequest = request;
                        return new HttpResponse(request, new HttpHeader { ContentType = "application/json" },
                            "{\"data\":{\"books\":[{\"id\":1}]}}", HttpStatusCode.OK);
                    }

                    return new HttpResponse(
                        request,
                        new HttpHeader { ContentType = "application/json" },
                        "{\"data\":{\"me\":[{\"username\":\"reader\",\"image\":{\"url\":\"https://example.test/avatar.png\"}}]}}",
                        HttpStatusCode.OK);
                });

            var controller = CreateController(config.Object, httpClient.Object);
            var response = controller.SaveToken(new HardcoverTokenRequest { Token = $" Authorization: Bearer {token} " });

            Assert.That(response.Result, Is.TypeOf<OkObjectResult>());
            Assert.That(capturedRequest, Is.Not.Null);
            Assert.That(capturedRequest.Method, Is.EqualTo(HttpMethod.Post));
            Assert.That(capturedRequest.Headers["Authorization"], Is.EqualTo($"Bearer {token}"));
            Assert.That(capturedRequest.Headers.ContainsKey("X-Api-Key"), Is.False);
            config.VerifySet(value => value.HardcoverApiToken = token, Times.Once);
            config.VerifySet(value => value.HardcoverUsername = "reader", Times.Once);
            config.VerifySet(value => value.HardcoverUserImageUrl = "https://example.test/avatar.png", Times.Once);
            config.VerifySet(value => value.HardcoverEnabled = true, Times.Once);
        }

        [TestCase(HttpStatusCode.Forbidden, "{\"error\":\"insufficient_scope\"}")]
        [TestCase(HttpStatusCode.OK, "{\"errors\":[{\"message\":\"forbidden\"}]}")]
        public void should_connect_catalog_token_without_profile_access(HttpStatusCode status, string body)
        {
            var config = new Mock<IConfigService>();
            config.SetupAllProperties();
            config.Object.HardcoverUsername = "previous";
            config.Object.HardcoverUserImageUrl = "previous.png";
            config.Setup(c => c.IsDefined(It.IsAny<string>())).Returns(true);
            var httpClient = new Mock<IHttpClient>();
            httpClient.Setup(client => client.Execute(It.IsAny<HttpRequest>()))
                .Returns<HttpRequest>(request =>
                {
                    var catalog = Encoding.UTF8.GetString(request.ContentData).Contains("books(");
                    return new HttpResponse(request, new HttpHeader { ContentType = "application/json" },
                        catalog ? "{\"data\":{\"books\":[{\"id\":1}]}}" : body, catalog ? HttpStatusCode.OK : status);
                });

            var controller = CreateController(config.Object, httpClient.Object);
            var response = controller.SaveToken(new HardcoverTokenRequest { Token = "catalog-only" });

            Assert.That(response.Result, Is.TypeOf<OkObjectResult>());
            Assert.That(config.Object.HardcoverApiToken, Is.EqualTo("catalog-only"));
            var readback = (HardcoverConfigResource)((OkObjectResult)controller.GetConfig().Result).Value;
            Assert.That(readback.Enabled && readback.HasToken, Is.True);
            Assert.That(readback.Username, Is.Empty);
            Assert.That(readback.AvatarUrl, Is.Empty);
            httpClient.Verify(client => client.Execute(It.IsAny<HttpRequest>()), Times.Exactly(2));
        }

        [TestCase(HttpStatusCode.Unauthorized, "{}", 400)]
        [TestCase(HttpStatusCode.Forbidden, "<html>blocked</html>", 503)]
        [TestCase(HttpStatusCode.Forbidden, "{}", 503)]
        [TestCase(HttpStatusCode.TooManyRequests, "", 503)]
        [TestCase(HttpStatusCode.OK, "<html>blocked</html>", 503)]
        [TestCase(HttpStatusCode.OK, "{\"data\":{\"books\":[]}}", 503)]
        [TestCase(HttpStatusCode.OK, "{\"errors\":[{\"message\":\"failed\"}],\"data\":{\"books\":[{\"id\":1}]}}", 503)]
        public void should_preserve_saved_account_when_catalog_check_fails(HttpStatusCode status, string body, int expected)
        {
            var config = new Mock<IConfigService>(MockBehavior.Strict);
            var client = new Mock<IHttpClient>();
            client.Setup(c => c.Execute(It.IsAny<HttpRequest>()))
                .Returns<HttpRequest>(request => new HttpResponse(request, new HttpHeader { ContentType = "application/json" }, body, status));
            var controller = CreateController(config.Object, client.Object);

            var response = controller.SaveToken(new HardcoverTokenRequest { Token = "invalid" });

            Assert.That(((ObjectResult)response.Result).StatusCode, Is.EqualTo(expected));
            config.VerifyNoOtherCalls();
            client.Verify(c => c.Execute(It.IsAny<HttpRequest>()), Times.Once);
        }

        [Test]
        public void should_reject_a_token_denied_catalog_access()
        {
            var config = new Mock<IConfigService>();
            var httpClient = new Mock<IHttpClient>();
            httpClient.Setup(client => client.Execute(It.IsAny<HttpRequest>()))
                .Returns<HttpRequest>(request => new HttpResponse(
                    request,
                    new HttpHeader { ContentType = "application/json" },
                    "{\"error\":\"insufficient_scope\"}",
                    HttpStatusCode.Forbidden));

            var controller = CreateController(config.Object, httpClient.Object);
            var response = controller.SaveToken(new HardcoverTokenRequest { Token = "scoped-pat" });
            var result = response.Result as BadRequestObjectResult;

            Assert.That(result, Is.Not.Null);
            Assert.That(JsonConvert.SerializeObject(result.Value), Does.Contain("read:catalog:data"));
            config.VerifySet(value => value.HardcoverApiToken = It.IsAny<string>(), Times.Never);
        }
    }
}
