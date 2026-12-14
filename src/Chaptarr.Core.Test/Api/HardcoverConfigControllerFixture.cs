using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Http;
using Chaptarr.Api.V1.Config;
using Microsoft.AspNetCore.Mvc;
using Moq;
using Newtonsoft.Json;
using NUnit.Framework;
using NzbDrone.Common.Http;
using NzbDrone.Core.Configuration;

namespace Chaptarr.Core.Test.Api
{
    [TestFixture]
    [NonParallelizable]
    public class HardcoverConfigControllerFixture
    {
        private static readonly string[] EnvironmentKeys = { "HARDCOVER_AUTH", "HARDCOVER_API_KEY", "HARDCOVER", "HARDCOVER_NATIVE" };

        private readonly Dictionary<string, string> _previousEnvironment = new();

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

            var controller = new HardcoverConfigController(config.Object, Mock.Of<IHttpClient>());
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
                    capturedRequest = request;
                    return new HttpResponse(
                        request,
                        new HttpHeader { ContentType = "application/json" },
                        "{\"data\":{\"me\":[{\"username\":\"reader\",\"image\":{\"url\":\"https://example.test/avatar.png\"}}]}}",
                        HttpStatusCode.OK);
                });

            var controller = new HardcoverConfigController(config.Object, httpClient.Object);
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

        [Test]
        public void should_explain_when_a_valid_token_lacks_profile_scope()
        {
            var config = new Mock<IConfigService>();
            var httpClient = new Mock<IHttpClient>();
            httpClient.Setup(client => client.Execute(It.IsAny<HttpRequest>()))
                .Returns<HttpRequest>(request => new HttpResponse(
                    request,
                    new HttpHeader { ContentType = "application/json" },
                    "{\"error\":\"insufficient_scope\"}",
                    HttpStatusCode.Forbidden));

            var controller = new HardcoverConfigController(config.Object, httpClient.Object);
            var response = controller.SaveToken(new HardcoverTokenRequest { Token = "scoped-pat" });
            var result = response.Result as BadRequestObjectResult;

            Assert.That(result, Is.Not.Null);
            Assert.That(JsonConvert.SerializeObject(result.Value), Does.Contain("read:me:content"));
            config.VerifySet(value => value.HardcoverApiToken = It.IsAny<string>(), Times.Never);
        }
    }
}
