using System;
using System.Collections.Generic;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using NLog;
using NUnit.Framework;
using NzbDrone.Core.Books;
using NzbDrone.Core.Messaging.Events;
using NzbDrone.Core.MetadataSource;

namespace Chaptarr.Core.Test.Books
{
    /// <summary>
    /// Author.Id is a local database key. It shares a numeric space with every provider's author
    /// ids, so sending it upstream asks the metadata server for whichever author happens to carry
    /// the same digits. An author with no provider identity has nothing to look up.
    /// </summary>
    [TestFixture]
    public class SeriesImportProviderIdentityFixture
    {
        private AuthorInfoProxy _authorInfo;
        private Author _author;

        [SetUp]
        public void SetUp()
        {
            _author = new Author
            {
                Id = 2514,
                Name = "Suzanne Forster"
            };
        }

        [Test]
        public void should_not_request_author_info_for_an_author_without_provider_identity()
        {
            var subject = BuildSubject();

            subject.ProcessSeriesForAuthor(_author.Id);

            Assert.That(_authorInfo.RequestedIds, Is.Empty,
                "an author with no provider identity has nothing to look up upstream");
        }

        [Test]
        public void should_request_author_info_by_provider_id_when_one_is_present()
        {
            _author.GoodreadsAuthorId = "gr:2514";
            var subject = BuildSubject();

            subject.ProcessSeriesForAuthor(_author.Id);

            Assert.That(_authorInfo.RequestedIds, Is.EqualTo(new[] { "gr:2514" }));
        }

        [Test]
        public void should_finish_series_snapshot_reconciliation_before_author_refresh_completes()
        {
            using var refreshStarted = new ManualResetEventSlim();
            using var continueRefresh = new ManualResetEventSlim();
            var refreshSeries = DispatchProxy.Create<IRefreshSeriesService, RefreshSeriesServiceProxy>();
            ((RefreshSeriesServiceProxy)(object)refreshSeries).OnRefresh = () =>
            {
                refreshStarted.Set();
                continueRefresh.Wait(TimeSpan.FromSeconds(5));
            };
            var subject = BuildSubject(refreshSeries);
            _author.Series = new List<Series>
            {
                new Series { HardcoverSeriesId = "hc:29395", Title = "The Primal Hunter", WorkCount = 18 }
            };

            var handler = Task.Run(() => subject.Handle(new NzbDrone.Core.Books.Events.AuthorRefreshCompleteEvent(_author)));
            try
            {
                Assert.That(refreshStarted.Wait(TimeSpan.FromSeconds(5)), Is.True,
                    "the authoritative series snapshot should reach the series reconciler");
                Assert.That(handler.Wait(TimeSpan.FromMilliseconds(100)), Is.False,
                    "the author refresh must not report completion while its series rows are still stale");
            }
            finally
            {
                continueRefresh.Set();
            }

            Assert.That(handler.Wait(TimeSpan.FromSeconds(5)), Is.True);
        }

        [Test]
        public void should_serialize_concurrent_series_snapshot_reconciliation_for_one_author()
        {
            using var firstRefreshStarted = new ManualResetEventSlim();
            using var secondHandlerStarted = new ManualResetEventSlim();
            using var continueFirstRefresh = new ManualResetEventSlim();
            var activeRefreshes = 0;
            var maximumActiveRefreshes = 0;
            var refreshCalls = 0;
            var refreshSeries = DispatchProxy.Create<IRefreshSeriesService, RefreshSeriesServiceProxy>();
            ((RefreshSeriesServiceProxy)(object)refreshSeries).OnRefresh = () =>
            {
                var active = Interlocked.Increment(ref activeRefreshes);
                Interlocked.Exchange(ref maximumActiveRefreshes, Math.Max(maximumActiveRefreshes, active));
                if (Interlocked.Increment(ref refreshCalls) == 1)
                {
                    firstRefreshStarted.Set();
                    continueFirstRefresh.Wait(TimeSpan.FromSeconds(5));
                }
                Interlocked.Decrement(ref activeRefreshes);
            };
            var subject = BuildSubject(refreshSeries);
            _author.Series = new List<Series>
            {
                new Series { HardcoverSeriesId = "hc:29395", Title = "The Primal Hunter", WorkCount = 18 }
            };
            var first = new NzbDrone.Core.Books.Events.AuthorRefreshCompleteEvent(_author);
            var second = new NzbDrone.Core.Books.Events.AuthorRefreshCompleteEvent(_author);

            var firstHandler = Task.Run(() => subject.Handle(first));
            try
            {
                Assert.That(firstRefreshStarted.Wait(TimeSpan.FromSeconds(5)), Is.True);
                var secondHandler = Task.Run(() =>
                {
                    secondHandlerStarted.Set();
                    subject.Handle(second);
                });
                Assert.That(secondHandlerStarted.Wait(TimeSpan.FromSeconds(5)), Is.True);
                Assert.That(secondHandler.Wait(TimeSpan.FromMilliseconds(100)), Is.False,
                    "same-author refreshes should wait for the current series reconciliation");
                continueFirstRefresh.Set();
                Assert.That(Task.WaitAll(new[] { firstHandler, secondHandler }, TimeSpan.FromSeconds(5)), Is.True);
            }
            finally
            {
                continueFirstRefresh.Set();
            }

            Assert.That(refreshCalls, Is.EqualTo(2));
            Assert.That(maximumActiveRefreshes, Is.EqualTo(1));
        }

        private SeriesImportService BuildSubject(IRefreshSeriesService refreshSeriesService = null)
        {
            var authorService = DispatchProxy.Create<IAuthorService, AuthorServiceProxy>();
            ((AuthorServiceProxy)(object)authorService).Authors = new List<Author> { _author };

            var bookService = DispatchProxy.Create<IBookService, BookServiceProxy>();
            ((BookServiceProxy)(object)bookService).Books = new List<Book>
            {
                new Book { Id = 1, AuthorId = _author.Id, Title = "Shameless" }
            };

            var authorInfo = DispatchProxy.Create<IProvideAuthorInfo, AuthorInfoProxy>();
            _authorInfo = (AuthorInfoProxy)(object)authorInfo;

            return new SeriesImportService(
                authorService,
                DispatchProxy.Create<ISeriesService, SeriesServiceProxy>(),
                bookService,
                refreshSeriesService ?? DispatchProxy.Create<IRefreshSeriesService, ThrowingProxy<IRefreshSeriesService>>(),
                authorInfo,
                DispatchProxy.Create<IEventAggregator, ThrowingProxy<IEventAggregator>>(),
                LogManager.GetLogger("SeriesImportProviderIdentityFixture"));
        }

        public class AuthorServiceProxy : DispatchProxy
        {
            public List<Author> Authors { get; set; } = new();

            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                if (targetMethod?.Name == nameof(IAuthorService.GetAllAuthors))
                {
                    return Authors;
                }

                throw new NotImplementedException($"Test proxy does not implement IAuthorService.{targetMethod?.Name}");
            }
        }

        public class BookServiceProxy : DispatchProxy
        {
            public List<Book> Books { get; set; } = new();

            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                if (targetMethod?.Name == nameof(IBookService.GetBooksByAuthor))
                {
                    return Books;
                }

                throw new NotImplementedException($"Test proxy does not implement IBookService.{targetMethod?.Name}");
            }
        }

        public class SeriesServiceProxy : DispatchProxy
        {
            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                if (targetMethod?.Name == nameof(ISeriesService.GetByAuthorId))
                {
                    return new List<Series>();
                }

                throw new NotImplementedException($"Test proxy does not implement ISeriesService.{targetMethod?.Name}");
            }
        }

        public class RefreshSeriesServiceProxy : DispatchProxy
        {
            public Action OnRefresh { get; set; }

            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                if (targetMethod?.Name == nameof(IRefreshSeriesService.RefreshSeriesInfo))
                {
                    OnRefresh?.Invoke();
                    return true;
                }

                throw new NotImplementedException($"Test proxy does not implement IRefreshSeriesService.{targetMethod?.Name}");
            }
        }

        public class AuthorInfoProxy : DispatchProxy
        {
            public List<string> RequestedIds { get; } = new();

            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                if (targetMethod?.Name == nameof(IProvideAuthorInfo.GetAuthorInfo))
                {
                    RequestedIds.Add((string)args[0]);
                    return new Author { Series = new List<Series>() };
                }

                throw new NotImplementedException($"Test proxy does not implement IProvideAuthorInfo.{targetMethod?.Name}");
            }
        }

        public class ThrowingProxy<T> : DispatchProxy
        {
            protected override object Invoke(MethodInfo targetMethod, object[] args)
            {
                throw new NotImplementedException($"Test proxy does not implement {typeof(T).Name}.{targetMethod?.Name}");
            }
        }
    }
}
