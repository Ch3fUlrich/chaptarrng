using DryIoc;
using DryIoc.Microsoft.DependencyInjection;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Hosting.Internal;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common;
using NzbDrone.Common.Cache;
using NzbDrone.Common.TPL;
using NzbDrone.Common.Composition.Extensions;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.RootFolders;
using NzbDrone.Core.Update;
using NzbDrone.Host;

namespace Chaptarr.Core.Test.Host
{
    [TestFixture]
    public class EventAggregatorCompositionFixture
    {
        [Test]
        public void should_resolve_event_aggregator_without_service_factory_scanning()
        {
            using var container = new Container(rules => rules.WithNzbDroneRules());
            container.RegisterInstance(LogManager.GetLogger(nameof(EventAggregatorCompositionFixture)));

            Bootstrap.RegisterEventAggregator(container);

            Assert.That(container.Resolve<ICacheManager>(), Is.TypeOf<CacheManager>());
            Assert.That(container.Resolve<IRateLimitService>(), Is.TypeOf<RateLimitService>());
            Assert.That(container.IsRegistered<ICheckUpdateService>(), Is.True);
            Assert.That(container.Resolve<IServiceFactory>(), Is.TypeOf<ServiceFactory>());
            Assert.That(container.Resolve<IEventAggregator>(), Is.TypeOf<EventAggregator>());
        }

        [Test]
        public void should_register_event_aggregator_explicitly()
        {
            using var container = new Container(rules => rules.WithNzbDroneRules());
            container.RegisterInstance(LogManager.GetLogger(nameof(EventAggregatorCompositionFixture)));
            container.RegisterInstance<IServiceFactory>(Mock.Of<IServiceFactory>());
            container.RegisterInstance(Mock.Of<IEventAggregator>());

            Bootstrap.RegisterEventAggregator(container);

            Assert.That(container.Resolve<IEventAggregator>(), Is.TypeOf<EventAggregator>());
        }

        [Test]
        public void should_register_config_service_for_startup_events()
        {
            using var container = new Container(rules => rules.WithNzbDroneRules());
            container.RegisterInstance(LogManager.GetLogger(nameof(EventAggregatorCompositionFixture)));
            container.RegisterInstance<IConfigRepository>(Mock.Of<IConfigRepository>());
            container.RegisterInstance<IRootFolderService>(Mock.Of<IRootFolderService>());

            Bootstrap.RegisterEventAggregator(container);

            Assert.That(container.Resolve<IConfigService>(), Is.TypeOf<ConfigService>());
        }

        [Test]
        public void should_resolve_host_lifetime_services_with_dryioc_host_builder()
        {
            using var container = new Container(rules => rules.WithNzbDroneRules());
            var builder = new HostBuilder()
                .UseServiceProviderFactory(new DryIocServiceProviderFactory(container))
                .ConfigureContainer<DryIocServiceProvider>(provider =>
                    Bootstrap.RegisterHostLifetimeServices(provider.Container));

            using var host = builder.Build();

            Assert.That(host.Services.GetRequiredService<IHostApplicationLifetime>(), Is.TypeOf<ApplicationLifetime>());
            Assert.That(host.Services.GetRequiredService<IHostLifetime>(), Is.TypeOf<ConsoleLifetime>());
        }
    }
}
