namespace NzbDrone.Core.Download.GrabBudget
{
    public partial class GrabBudgetService
    {
        private static readonly object ReservationLock = new();

        public (GrabBudgetResult Budget, GrabBudgetReservation Reservation) ReserveGrab(
            int grabbedThisRun, int activeQueueCount, bool interactive = false)
        {
            lock (ReservationLock)
            {
                if (!_configService.GrabBudgetEnabled || (interactive && !_configService.GrabBudgetApplyToInteractive))
                {
                    return (GrabBudgetResult.Allow(), null);
                }

                var now = _clock.UtcNow;
                var budget = CheckBudget(grabbedThisRun, activeQueueCount, now);
                if (!budget.Allowed)
                {
                    return (budget, null);
                }

                Prune(now);
                var entry = _repository.Insert(new GrabBudgetLog { GrabbedAt = now });
                return (budget, new GrabBudgetReservation(() => ReleaseReservation(entry.Id)));
            }
        }

        private void ReleaseReservation(int id)
        {
            lock (ReservationLock)
            {
                _repository.Delete(id);
            }
        }
    }
}
