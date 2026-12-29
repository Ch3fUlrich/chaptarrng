using System;
using System.Threading;

namespace NzbDrone.Core.Download.GrabBudget
{
    public sealed class GrabBudgetReservation : IDisposable
    {
        private Action<bool> _finish;

        internal GrabBudgetReservation(DateTime startedAt, Action<bool> finish)
        {
            StartedAt = startedAt;
            _finish = finish;
        }

        public DateTime StartedAt { get; }

        public void Complete() => Interlocked.Exchange(ref _finish, null)?.Invoke(true);

        public void Dispose() => Interlocked.Exchange(ref _finish, null)?.Invoke(false);
    }
}
