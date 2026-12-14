using System.Net;
using Chaptarr.Http.Authentication;
using Microsoft.AspNetCore.Http;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Configuration;

namespace Chaptarr.Core.Test.Http.Authentication
{
    public class TrustedNetworkPolicyFixture
    {
        [TestCase("127.0.0.1", null, null, false, true)]
        [TestCase("192.168.0.2", "X-Forwarded-For", "192.168.0.3, 127.0.0.1", false, true)]
        [TestCase("192.168.0.2", "X-Forwarded-For", "192.0.2.10, 192.168.0.3", false, false)]
        [TestCase("127.0.0.1", "Forwarded", "for=\"[::1]:443\";proto=https", false, true)]
        [TestCase("127.0.0.1", "Forwarded", "proto=https", false, false)]
        [TestCase("127.0.0.1", "X-Real-IP", "100.64.0.5", true, true)]
        [TestCase("127.0.0.1", "X-Real-IP", "100.64.0.5", false, false)]
        [TestCase("192.0.2.10", null, null, false, false)]
        public void local_login_policy_requires_all_known_hops_to_be_local(
            string peer, string header, string value, bool trustCgnat, bool expected)
        {
            var config = new Mock<IConfigFileProvider>();
            config.SetupGet(provider => provider.TrustCgnatIpAddresses).Returns(trustCgnat);
            var context = new DefaultHttpContext();
            context.Connection.RemoteIpAddress = IPAddress.Parse(peer);
            if (header != null)
            {
                context.Request.Headers[header] = value;
            }

            Assert.That(TrustedNetworkPolicy.IsLocalOrTrusted(context, config.Object), Is.EqualTo(expected));

            TrustedNetworkPolicy.CaptureRequestOrigin(context, config.Object);
            // Forwarding middleware can consume an address header after origin capture.
            context.Request.Headers.Clear();
            Assert.That(TrustedNetworkPolicy.IsLocalOrTrusted(context.Request, config.Object), Is.EqualTo(expected));
        }
    }
}
