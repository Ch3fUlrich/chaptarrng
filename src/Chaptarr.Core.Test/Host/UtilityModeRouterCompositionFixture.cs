using System.Collections.Generic;
using DryIoc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;
using Moq;
using NLog;
using NUnit.Framework;
using NzbDrone.Common;
using NzbDrone.Common.Composition.Extensions;
using NzbDrone.Common.EnvironmentInfo;
using NzbDrone.Common.Options;
using NzbDrone.Common.Processes;
using NzbDrone.Core.Configuration;
using NzbDrone.Core.Datastore;
using NzbDrone.Host;
using NzbDrone.Host.AccessControl;

namespace Chaptarr.Core.Test.Host
{
    [TestFixture]
    public class UtilityModeRouterCompositionFixture
    {
        [Test]
        public void should_register_rollback_utility_dependencies_explicitly()
        {
            using var container = new Container(rules => rules.WithNzbDroneRules());
            var configuration = new ConfigurationBuilder()
                .AddInMemoryCollection(new Dictionary<string, string>
                {
                    ["Chaptarr:Postgres:Host"] = "rollback-db"
                })
                .Build();

            Bootstrap.RegisterUtilityOptions(container, configuration);
            Bootstrap.RegisterRemoteAccessAdapter(container);
            Bootstrap.RegisterConfigFileProvider(container);

            Assert.That(container.Resolve<IOptions<PostgresOptions>>().Value.Host, Is.EqualTo("rollback-db"));
            Assert.That(container.IsRegistered<IOptions<AppOptions>>(), Is.True);
            Assert.That(container.IsRegistered<IOptions<AuthOptions>>(), Is.True);
            Assert.That(container.IsRegistered<IOptions<ServerOptions>>(), Is.True);
            Assert.That(container.IsRegistered<IOptions<LogOptions>>(), Is.True);
            Assert.That(container.IsRegistered<IOptions<UpdateOptions>>(), Is.True);
            Assert.That(container.IsRegistered<IRemoteAccessAdapter>(), Is.True);
            Assert.That(container.IsRegistered<IConfigFileProvider>(), Is.True);
        }

        [Test]
        public void should_not_resolve_config_service_while_composing_migration_utility_router()
        {
            var configServiceResolved = false;
            using var container = new Container(rules => rules.WithNzbDroneRules());
            container.RegisterDelegate<IConfigService>(
                _ =>
                {
                    configServiceResolved = true;
                    return Mock.Of<IConfigService>();
                },
                Reuse.Singleton);
            container.RegisterInstance<NzbDrone.Common.IServiceProvider>(Mock.Of<NzbDrone.Common.IServiceProvider>());
            container.RegisterInstance<IConsoleService>(Mock.Of<IConsoleService>());
            container.RegisterInstance<IProcessProvider>(Mock.Of<IProcessProvider>());
            container.RegisterInstance<IRemoteAccessAdapter>(Mock.Of<IRemoteAccessAdapter>());
            container.RegisterInstance<IAppFolderFactory>(Mock.Of<IAppFolderFactory>());
            container.RegisterInstance<IConnectionStringFactory>(Mock.Of<IConnectionStringFactory>());
            container.RegisterInstance<IConfigFileProvider>(Mock.Of<IConfigFileProvider>());
            container.RegisterInstance<IStartupContext>(new StartupContext("-preview-bookshelf-migration"));
            container.RegisterInstance(LogManager.GetLogger(nameof(UtilityModeRouterCompositionFixture)));
            Bootstrap.RegisterUtilityModeRouter(container);

            _ = container.Resolve<IUtilityModeRouter>();

            Assert.That(configServiceResolved, Is.False,
                "Resolving utility mode dependencies must not instantiate the main database before the selected command runs.");
        }
    }
}
