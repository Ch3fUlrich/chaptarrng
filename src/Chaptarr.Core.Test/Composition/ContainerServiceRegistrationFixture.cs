using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Dapper;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using NUnit.Framework;
using NzbDrone.Common.EnvironmentInfo;
using NzbDrone.Core.Datastore;
using NzbDrone.Core.Download;
using NzbDrone.Core.RemotePathMappings;
using NzbDrone.Core.RootFolders;
using NzbDrone.Host;

namespace Chaptarr.Core.Test.Composition
{
    [TestFixture]
    public class ContainerServiceRegistrationFixture
    {
        private IHost _host;
        private DirectoryInfo _appData;
        private IMainDatabase _database;

        [SetUp]
        public void Setup()
        {
            _appData = Directory.CreateTempSubdirectory("chaptarr-rpm-");
            var args = new[] { $"-data={_appData.FullName}" };
            _host = Bootstrap.CreateConsoleHostBuilder(args, new StartupContext(args)).Build();
            _database = Resolve<IMainDatabase>();
        }

        [TearDown]
        public void TearDown()
        {
            _host?.Dispose();
            _appData?.Delete(recursive: true);
        }

        private T Resolve<T>() => _host.Services.GetRequiredService<T>();

        private List<Type> ImplTypes<T>() => _host.Services.GetServices<T>().Select(service => service.GetType()).ToList();

        [Test]
        public void should_resolve_the_real_remote_path_mapping_service()
        {
            var service = Resolve<IRemotePathMappingService>();

            Assert.That(service, Is.TypeOf<RemotePathMappingService>(),
                $"DI resolved IRemotePathMappingService to {service.GetType().FullName}");
        }

        [Test]
        public void should_resolve_the_working_endpoints_services_the_same_way()
        {
            // These back the download client (GET /api/v1/downloadclient) and root folder
            // (GET /api/v1/rootfolder) endpoints, which kept working when the mappings
            // endpoint did not.
            Assert.That(Resolve<IDownloadClientFactory>(), Is.TypeOf<DownloadClientFactory>());
            Assert.That(Resolve<IRootFolderService>(), Is.TypeOf<RootFolderService>());
        }

        [Test]
        public void should_register_exactly_one_implementation_per_service_interface()
        {
            Assert.That(ImplTypes<IRemotePathMappingService>(),
                Is.EqualTo(new[] { typeof(RemotePathMappingService) }),
                "IRemotePathMappingService must only be implemented by RemotePathMappingService in the container");

            Assert.That(ImplTypes<IDownloadClientFactory>(),
                Is.EqualTo(new[] { typeof(DownloadClientFactory) }),
                "IDownloadClientFactory must only be implemented by DownloadClientFactory in the container");

            Assert.That(ImplTypes<IRootFolderService>(),
                Is.EqualTo(new[] { typeof(RootFolderService) }),
                "IRootFolderService must only be implemented by RootFolderService in the container");
        }

        [Test]
        public void resolved_remote_path_mapping_service_should_read_and_write_the_database()
        {
            using (var connection = _database.OpenConnection())
            {
                connection.Execute(
                    @"INSERT INTO RemotePathMappings (Id, DownloadClientId, Host, RemotePath, LocalPath)
                      VALUES (1, 0, 'download.example', '/remote/completed/', '/downloads/')");
            }

            var service = Resolve<IRemotePathMappingService>();

            Assert.That(service.All().Select(m => m.RemotePath), Is.EqualTo(new[] { "/remote/completed/" }),
                "All() must return rows present in the database");
            Assert.That(service.Get(1), Is.Not.Null, "Get(1) must return the inserted row");

            service.Add(new RemotePathMapping
            {
                DownloadClientId = 0,
                Host = "download.example",
                RemotePath = "/remote/queued/",
                LocalPath = _appData.FullName
            });

            using (var connection = _database.OpenConnection())
            {
                Assert.That(connection.ExecuteScalar<int>("SELECT COUNT(*) FROM RemotePathMappings"), Is.EqualTo(2),
                    "Add() must persist the mapping");
            }
        }
    }
}
