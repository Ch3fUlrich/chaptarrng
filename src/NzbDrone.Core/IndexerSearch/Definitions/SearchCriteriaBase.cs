using System.Collections.Generic;
using System.Text;
using System.Text.RegularExpressions;
using NzbDrone.Common.EnsureThat;
using NzbDrone.Common.Extensions;
using NzbDrone.Core.Books;

namespace NzbDrone.Core.IndexerSearch.Definitions
{
    public abstract class SearchCriteriaBase
    {
        private static readonly Regex NonWord = new Regex(@"[^\w`'’]", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        private static readonly Regex BeginningThe = new Regex(@"^the\s", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly char[] GermanSpecialLetters = { 'ä', 'ö', 'ü', 'Ä', 'Ö', 'Ü', 'ß', 'ẞ' };

        public virtual bool MonitoredBooksOnly { get; set; } = true;
        public virtual bool UserInvokedSearch { get; set; }
        public virtual bool InteractiveSearch { get; set; }

        public Author Author { get; set; }
        public List<Book> Books { get; set; }
        public List<Book> AuthorCatalog { get; set; }

        public string AuthorQuery => GetQueryTitle(Author.Name);

        /// <summary>Author query in the German ASCII spelling (ae/oe/ue/ss); null when the name has no such letter.</summary>
        public string AuthorQueryTransliterated => GetTransliteratedQueryTitle(Author.Name);

        public static string GetQueryTitle(string title)
        {
            Ensure.That(title, () => title).IsNotNullOrWhiteSpace();

            // Most VA books are listed as VA, not Various Authors
            // TODO: Needed in Chaptarr??
            if (title == "Various Authors")
            {
                title = "VA";
            }

            var cleanTitle = BeginningThe.Replace(title, string.Empty);

            cleanTitle = cleanTitle.Replace(" & ", " ");
            cleanTitle = cleanTitle.Replace(".", " ");
            cleanTitle = NonWord.Replace(cleanTitle, "+");

            //remove any repeating +s
            cleanTitle = Regex.Replace(cleanTitle, @"\+{2,}", "+");
            cleanTitle = cleanTitle.RemoveAccent();
            cleanTitle = cleanTitle.Trim('+', ' ');

            return cleanTitle.Length == 0 ? title : cleanTitle;
        }

        /// <summary>
        /// Query in the German ASCII spelling (ae/oe/ue/ss) that release names commonly use, next to the
        /// accent-stripped query (a/o/u). Null when the title has no such letter.
        /// </summary>
        public static string GetTransliteratedQueryTitle(string title)
        {
            if (string.IsNullOrWhiteSpace(title))
            {
                return null;
            }

            var composed = title.Normalize(NormalizationForm.FormC);

            if (composed.IndexOfAny(GermanSpecialLetters) < 0)
            {
                return null;
            }

            return GetQueryTitle(composed.Replace("ä", "ae")
                                         .Replace("ö", "oe")
                                         .Replace("ü", "ue")
                                         .Replace("Ä", "Ae")
                                         .Replace("Ö", "Oe")
                                         .Replace("Ü", "Ue")
                                         .Replace("ß", "ss")
                                         .Replace("ẞ", "SS"));
        }
    }
}
