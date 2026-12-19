using DryIoc;
using Moq;
using NUnit.Framework;
using NzbDrone.Common.Disk;
using NzbDrone.Common.EnvironmentInfo;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Datastore.Extensions;

namespace Chaptarr.Core.Test.Datastore
{
    [TestFixture]
    public class DatabaseCompositionFixture
    {
        [Test]
        public void should_resolve_restore_service_without_assembly_scanning()
        {
            using var container = new Container();
            container.RegisterInstance(Mock.Of<IDiskProvider>());
            container.RegisterInstance(Mock.Of<IAppFolderInfo>());
            container.AddDatabase();

            Assert.That(container.IsRegistered<IPostgresDatabaseInspector>(), Is.True);
            Assert.That(container.IsRegistered<IConnectionStringFactory>(), Is.True);

            var service = container.Resolve<IRestoreDatabase>();
            Assert.That(service, Is.TypeOf<DatabaseRestorationService>());
            Assert.That(container.Resolve<IRestoreDatabase>(), Is.SameAs(service));
        }
    }
}
