using System.Collections.Generic;
using System.Linq;

namespace NzbDrone.Core.Download.GrabBudget
{
    internal sealed class GrabBudgetDetails
    {
        private const int MaxLines = 1000;
        private readonly List<string> _lines = new();
        private int _totalLines;

        public bool HasSpace => _lines.Count < MaxLines;

        public void Add(string line)
        {
            _totalLines++;
            if (HasSpace)
            {
                _lines.Add(line);
            }
        }

        public void Append(GrabBudgetDetails details)
        {
            _lines.AddRange(details._lines.Take(MaxLines - _lines.Count));
            _totalLines += details._totalLines;
        }

        public string Format(string summary = null)
        {
            IEnumerable<string> lines = _lines;
            if (summary != null)
            {
                lines = lines.Prepend(summary);
            }

            var omitted = _totalLines - _lines.Count;
            if (omitted > 0)
            {
                lines = lines.Append($"[truncated] {omitted} line(s) omitted");
            }

            return string.Join("\n", lines);
        }
    }
}
