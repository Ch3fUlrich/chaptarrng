using System.Collections.Generic;
using System.Threading.Tasks;
using NzbDrone.Core.DecisionEngine;
using NzbDrone.Core.Download;
using NzbDrone.Core.Download.GrabBudget;

namespace NzbDrone.Core.IndexerSearch
{
    internal sealed class GrabCommandRun(IProcessDownloadDecisions processor, int initialQueueCount)
    {
        private int _grabbed;
        private int _wouldGrab;

        public bool Stopped { get; private set; }

        public async Task<int> Process(List<DownloadDecision> decisions)
        {
            var result = await processor.ProcessCommandDecisions(decisions, new ScheduledGrabBudget(_grabbed, _wouldGrab, initialQueueCount));
            _grabbed += result.Grabbed.Count;
            _wouldGrab += result.WouldGrabCount;
            Stopped = result.Budget is { Allowed: false, StopReason: not GrabBudgetStopReason.IndexerCooldown };
            return result.Grabbed.Count;
        }
    }
}
