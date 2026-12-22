using System.Collections.Generic;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download.GrabBudget;

namespace NzbDrone.Core.Download
{
    public class ProcessedDecisions
    {
        public List<DownloadDecision> Grabbed { get; set; }
        public List<DownloadDecision> Pending { get; set; }
        public List<DownloadDecision> Rejected { get; set; }
        public int WouldGrabCount { get; init; }
        public GrabBudgetResult Budget { get; init; } = GrabBudgetResult.Allow();
        internal GrabBudgetDetails BatchDetails { get; init; }

        public ProcessedDecisions(List<DownloadDecision> grabbed, List<DownloadDecision> pending, List<DownloadDecision> rejected)
        {
            Grabbed = grabbed;
            Pending = pending;
            Rejected = rejected;
        }
    }
}
