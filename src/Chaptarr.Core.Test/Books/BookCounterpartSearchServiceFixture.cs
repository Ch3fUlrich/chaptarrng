using System.Collections.Generic;
using System.Linq;
using Moq;
using NUnit.Framework;
using NzbDrone.Core.Books;

namespace Chaptarr.Core.Test.Books
{
    [TestFixture]
    public class BookCounterpartSearchServiceFixture
    {
        [Test]
        public void should_resolve_unique_tracked_work_counterparts_and_skip_missing_or_unmatched_books()
        {
            var sourceBooks = new List<Book>
            {
                new Book { Id = 1, MediaType = BookMediaType.Ebook, HardcoverBookId = "hc:work-1" },
                new Book { Id = 2, MediaType = BookMediaType.Ebook, GoodreadsWorkId = "gr:work-2" },
                new Book { Id = 3, MediaType = BookMediaType.Ebook, ASIN = "B00SHARED" }
            };
            var counterpart = new Book { Id = 11, MediaType = BookMediaType.Audiobook, HardcoverBookId = "hc:work-1" };
            var books = new Mock<IBookService>();
            books.Setup(service => service.GetExistingBooks(It.Is<IEnumerable<int>>(ids => ids.SequenceEqual(new[] { 1, 2, 3, 99 }))))
                .Returns(sourceBooks);
            books.Setup(service => service.FindAllByWorkProviderId("hc", "hc:work-1", BookMediaType.Audiobook))
                .Returns(new List<Book> { counterpart });
            books.Setup(service => service.FindAllByWorkProviderId("gr", "gr:work-2", BookMediaType.Audiobook))
                .Returns(new List<Book>());

            var subject = new BookCounterpartSearchService(books.Object);
            var result = subject.Resolve(new[] { 1, 2, 3, 99, 1, 0 });

            Assert.That(result.BookIds, Is.EqualTo(new[] { 11 }));
            Assert.That(result.SkippedBookCount, Is.EqualTo(3));
            books.Verify(service => service.FindAllByWorkProviderId("hc", "hc:work-1", BookMediaType.Audiobook), Times.Once);
        }

        [Test]
        public void should_skip_ambiguous_counterparts_instead_of_choosing_one()
        {
            var source = new Book { Id = 1, MediaType = BookMediaType.Audiobook, OpenLibraryWorkId = "ol:OL123W" };
            var books = new Mock<IBookService>();
            books.Setup(service => service.GetExistingBooks(It.IsAny<IEnumerable<int>>()))
                .Returns(new List<Book> { source });
            books.Setup(service => service.FindAllByWorkProviderId("ol", "ol:OL123W", BookMediaType.Ebook))
                .Returns(new List<Book>
                {
                    new Book { Id = 10, MediaType = BookMediaType.Ebook },
                    new Book { Id = 11, MediaType = BookMediaType.Ebook }
                });

            var result = new BookCounterpartSearchService(books.Object).Resolve(new[] { 1 });

            Assert.That(result.BookIds, Is.Empty);
            Assert.That(result.SkippedBookCount, Is.EqualTo(1));
        }

        [Test]
        public void should_deduplicate_selected_works_and_search_the_other_format()
        {
            var first = new Book { Id = 1, MediaType = BookMediaType.Ebook, HardcoverBookId = "hc:work-1" };
            var second = new Book { Id = 2, MediaType = BookMediaType.Ebook, HardcoverBookId = "hc:work-1" };
            var counterpart = new Book { Id = 11, MediaType = BookMediaType.Audiobook };
            var books = new Mock<IBookService>();
            books.Setup(service => service.GetExistingBooks(It.IsAny<IEnumerable<int>>()))
                .Returns(new List<Book> { first, second });
            books.Setup(service => service.FindAllByWorkProviderId("hc", "hc:work-1", BookMediaType.Audiobook))
                .Returns(new List<Book> { counterpart });

            var result = new BookCounterpartSearchService(books.Object).Resolve(new[] { 1, 2 });

            Assert.That(result.BookIds, Is.EqualTo(new[] { 11 }));
            Assert.That(result.SkippedBookCount, Is.Zero);
            books.Verify(service => service.FindAllByWorkProviderId("hc", "hc:work-1", BookMediaType.Audiobook), Times.Once);
        }
    }
}
