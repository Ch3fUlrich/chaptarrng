using System;
using System.Threading;

namespace NzbDrone.Core.Download.GrabBudget
{
    public sealed class GrabBudgetReservation : IDisposable
    {
        private Action _release;

        internal GrabBudgetReservation(Action release)
        {
            _release = release;
        }

        public void Complete() => Interlocked.Exchange(ref _release, null);

        public void Dispose() => Interlocked.Exchange(ref _release, null)?.Invoke();
    }
}
