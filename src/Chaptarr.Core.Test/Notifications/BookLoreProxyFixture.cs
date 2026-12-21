using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Threading.Tasks;
using Chaptarr.Core.Test.Indexers;
using NLog;
using NUnit.Framework;
using NzbDrone.Common.Http;
using NzbDrone.Core.Notifications.BookLore;

namespace Chaptarr.Core.Test.Notifications
{
    [TestFixture]
    public class BookLoreProxyFixture
    {
        private static BookLoreSettings Settings => new()
        {
            BaseUrl = "https://booklore.example/library",
            Username = "reader",
            Password = "test-password"
        };

        [Test]
        public void should_authenticate_without_following_redirects()
        {
            var transport = new DirectDownloadTestHttp();
            transport.AddRoute(url => url.EndsWith("/library/api/v1/auth/login"), request =>
            {
                Assert.That(request.AllowAutoRedirect, Is.False);
                return Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}"));
            });

            Assert.That(Create(transport).Test(Settings), Is.Null);
            Assert.That(transport.RequestedUrls.Count, Is.EqualTo(1));
        }

        [Test]
        public void should_stream_file_with_bearer_token_and_preserve_source()
        {
            var path = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(path, "test-book-content");
            try
            {
                var transport = new DirectDownloadTestHttp();
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                    Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}")));
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), async request =>
                {
                    Assert.Multiple(() =>
                    {
                        Assert.That(request.AllowAutoRedirect, Is.False);
                        Assert.That(request.Headers.GetSingleValue("Authorization"), Is.EqualTo("Bearer test-token"));
                        Assert.That(request.ContentData, Is.Null);
                        Assert.That(request.Content.Headers.ContentType.MediaType, Is.EqualTo("multipart/form-data"));
                    });
                    var multipart = await request.Content.ReadAsStringAsync();
                    Assert.That(multipart, Does.Contain("test-book-content"));
                    Assert.That(multipart, Does.Contain(Path.GetFileName(path)));
                    return new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.OK);
                });

                Create(transport).UploadFiles(Settings, new[] { path, path });

                Assert.That(transport.RequestedUrls.Count, Is.EqualTo(2));
                Assert.That(File.ReadAllText(path), Is.EqualTo("test-book-content"));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Test]
        public void should_skip_empty_import_without_authenticating()
        {
            var transport = new DirectDownloadTestHttp();
            Create(transport).UploadFiles(Settings, Array.Empty<string>());
            Assert.That(transport.RequestedUrls, Is.Empty);
        }

        [Test]
        public void should_retry_booklore_login_after_token_conflict()
        {
            var path = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(path, "test-book-content");
            try
            {
                var transport = new DirectDownloadTestHttp();
                var loginAttempts = 0;
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                {
                    loginAttempts++;
                    if (loginAttempts == 1)
                    {
                        throw new HttpException(request, new HttpResponse(request, new HttpHeader(),
                            "{\"status\":400,\"message\":\"A data conflict occurred. The operation could not be completed.\"}",
                            HttpStatusCode.BadRequest));
                    }

                    return Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}"));
                });
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), request =>
                    Task.FromResult(new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.OK)));

                Create(transport).UploadFiles(Settings, new[] { path });

                Assert.That(loginAttempts, Is.EqualTo(2));
                Assert.That(transport.RequestedUrls.Count, Is.EqualTo(3));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Test]
        public void should_report_booklore_bad_credentials_without_retrying()
        {
            var transport = new DirectDownloadTestHttp();
            transport.AddRoute(_ => true, request =>
                throw new HttpException(request, new HttpResponse(request, new HttpHeader(),
                    "{\"status\":400,\"message\":\"Invalid credentials\"}", HttpStatusCode.BadRequest)));

            var failure = Create(transport).Test(Settings);

            Assert.Multiple(() =>
            {
                Assert.That(failure.PropertyName, Is.EqualTo(nameof(BookLoreSettings.Password)));
                Assert.That(transport.RequestedUrls.Count, Is.EqualTo(1));
            });
        }

        [TestCase("{}")]
        [TestCase("{\"accessToken\":\"\"}")]
        public void should_reject_login_without_access_token(string payload)
        {
            var transport = new DirectDownloadTestHttp();
            transport.AddRoute(_ => true, request => Task.FromResult(new HttpResponse(request, new HttpHeader(), payload)));
            Assert.That(Create(transport).Test(Settings), Is.Not.Null);
        }

        [Test]
        public void should_continue_after_failed_file_retry_once_and_report_failure()
        {
            var good = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            var bad = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(good, "good-content");
            File.WriteAllText(bad, "bad-content");
            try
            {
                var transport = new DirectDownloadTestHttp();
                var badAttempts = 0;
                var goodUploads = 0;
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                    Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}")));
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), async request =>
                {
                    var body = await request.Content.ReadAsStringAsync();
                    if (body.Contains("bad-content"))
                    {
                        badAttempts++;
                        throw new HttpException(request, new HttpResponse(request, new HttpHeader(), "boom", HttpStatusCode.BadGateway));
                    }

                    goodUploads++;
                    return new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.OK);
                });

                Assert.Throws<AggregateException>(() => Create(transport, TimeSpan.Zero).UploadFiles(Settings, new[] { bad, good }));

                Assert.Multiple(() =>
                {
                    Assert.That(badAttempts, Is.EqualTo(2));
                    Assert.That(goodUploads, Is.EqualTo(1));
                    Assert.That(File.Exists(bad), Is.True);
                    Assert.That(File.Exists(good), Is.True);
                });
            }
            finally
            {
                File.Delete(good);
                File.Delete(bad);
            }
        }

        [Test]
        public void should_not_retry_missing_file()
        {
            var transport = new DirectDownloadTestHttp();
            var uploadRequests = 0;
            transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}")));
            transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), request =>
            {
                uploadRequests++;
                return Task.FromResult(new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.OK));
            });

            var ex = Assert.Throws<AggregateException>(() => Create(transport, TimeSpan.Zero).UploadFiles(Settings, new[] { "/nonexistent/booklore-missing.epub" }));

            Assert.Multiple(() =>
            {
                Assert.That(ex.InnerExceptions.Single(), Is.InstanceOf<FileNotFoundException>());
                Assert.That(uploadRequests, Is.EqualTo(0));
                Assert.That(transport.RequestedUrls.Count, Is.EqualTo(1));
            });
        }

        [Test]
        public void should_relogin_once_when_the_token_expires_mid_batch()
        {
            var first = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            var second = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(first, "first-content");
            File.WriteAllText(second, "second-content");
            try
            {
                var transport = new DirectDownloadTestHttp();
                var logins = 0;
                var tokensSeen = new System.Collections.Generic.List<string>();
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                {
                    logins++;
                    return Task.FromResult(new HttpResponse(request, new HttpHeader(), $"{{\"accessToken\":\"token-{logins}\"}}"));
                });
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), request =>
                {
                    var token = request.Headers.GetSingleValue("Authorization");
                    tokensSeen.Add(token);
                    if (token == "Bearer token-1" && tokensSeen.Count == 1)
                    {
                        throw new HttpException(request, new HttpResponse(request, new HttpHeader(), "expired", HttpStatusCode.Unauthorized));
                    }

                    return Task.FromResult(new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.OK));
                });

                Create(transport, TimeSpan.Zero).UploadFiles(Settings, new[] { first, second });

                Assert.Multiple(() =>
                {
                    Assert.That(logins, Is.EqualTo(2));
                    Assert.That(tokensSeen, Is.EqualTo(new[] { "Bearer token-1", "Bearer token-2", "Bearer token-2" }));
                });
            }
            finally
            {
                File.Delete(first);
                File.Delete(second);
            }
        }

        [Test]
        public void should_retry_connection_failure_without_response_and_stop_retrying_after_a_second_failure()
        {
            var a = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            var b = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(a, "a-content");
            File.WriteAllText(b, "b-content");
            try
            {
                var transport = new DirectDownloadTestHttp();
                var uploads = 0;
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                    Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}")));
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), request =>
                {
                    uploads++;
                    throw new HttpException(request, null);
                });

                var ex = Assert.Throws<AggregateException>(() => Create(transport, TimeSpan.Zero).UploadFiles(Settings, new[] { a, b }));

                Assert.Multiple(() =>
                {
                    Assert.That(uploads, Is.EqualTo(3), "first file: attempt + one retry; second file: single attempt");
                    Assert.That(ex.InnerExceptions, Has.Count.EqualTo(2));
                });
            }
            finally
            {
                File.Delete(a);
                File.Delete(b);
            }
        }

        [Test]
        public void should_report_login_failure_as_aggregate_exception()
        {
            var transport = new DirectDownloadTestHttp();
            transport.AddRoute(_ => true, request =>
                throw new HttpException(request, new HttpResponse(request, new HttpHeader(), "no", HttpStatusCode.Unauthorized)));

            var path = Path.Combine(Path.GetTempPath(), $"booklore-{Guid.NewGuid():N}.epub");
            File.WriteAllText(path, "x");
            try
            {
                Assert.Throws<AggregateException>(() => Create(transport, TimeSpan.Zero).UploadFiles(Settings, new[] { path }));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [TestCase(true, 2)]
        [TestCase(false, 1)]
        public void should_retry_transport_failure_but_not_redirect(bool connectionFailure, int expectedAttempts)
        {
            var path = Path.GetTempFileName();
            try
            {
                var transport = new DirectDownloadTestHttp();
                var attempts = 0;
                transport.AddRoute(url => url.EndsWith("/auth/login"), request =>
                    Task.FromResult(new HttpResponse(request, new HttpHeader(), "{\"accessToken\":\"test-token\"}")));
                transport.AddRoute(url => url.EndsWith("/files/upload/bookdrop"), request =>
                {
                    attempts++;
                    if (connectionFailure)
                    {
                        throw new HttpRequestException(HttpRequestError.ConnectionError, "connection refused");
                    }

                    return Task.FromResult(new HttpResponse(request, new HttpHeader(), string.Empty, HttpStatusCode.Redirect));
                });

                Assert.Throws<AggregateException>(() => Create(transport).UploadFiles(Settings, new[] { path }));
                Assert.That(attempts, Is.EqualTo(expectedAttempts));
            }
            finally
            {
                File.Delete(path);
            }
        }

        private static BookLoreProxy Create(DirectDownloadTestHttp transport, TimeSpan? retryDelay = null) =>
            new(transport.CreateClient(), LogManager.GetCurrentClassLogger()) { RetryDelay = retryDelay ?? TimeSpan.Zero };
    }
}
