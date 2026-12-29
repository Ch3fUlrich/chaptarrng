using System;
using System.Collections.Generic;
using System.Diagnostics;
using NzbDrone.Core.Lifecycle;
using NzbDrone.Core.Queue;

namespace NzbDrone.Core.Download.GrabBudget
{
    public partial class GrabBudgetService
    {
        private static readonly object ReservationLock = new();
        private int _inFlight;
        private bool _recoveredReservations;
        private static readonly TimeSpan QueueRefreshGrace = TimeSpan.FromMinutes(5);
        private readonly Queue<(long Completion, DateTime Expires)> _awaitingQueueRefresh = new();

        public (GrabBudgetResult Budget, GrabBudgetReservation Reservation) ReserveGrab(
            int grabbedThisRun, int activeQueueCount, bool interactive = false)
        {
            lock (ReservationLock)
            {
                if (!_configService.GrabBudgetEnabled || (interactive && !_configService.GrabBudgetApplyToInteractive))
                {
                    return (GrabBudgetResult.Allow(), null);
                }

                RecoverUnfinishedReservations();
                var now = _clock.UtcNow;
                while (_awaitingQueueRefresh.TryPeek(out var pending) && pending.Expires <= now)
                {
                    _awaitingQueueRefresh.Dequeue();
                }

                var limitsQueue = _configService.GrabBudgetMaxActiveQueue > 0;
                var queueCount = limitsQueue
                    ? Math.Max(activeQueueCount, (_queueService?.GetQueue()?.Count ?? activeQueueCount) + _awaitingQueueRefresh.Count) + _inFlight
                    : activeQueueCount;
                var budget = CheckBudget(grabbedThisRun, queueCount, now);
                if (!budget.Allowed)
                {
                    return (budget, null);
                }

                Prune(now);
                var entry = _repository.Insert(new GrabBudgetLog { GrabbedAt = now, ReservationStartedAt = now });
                _inFlight++;
                return (budget, new GrabBudgetReservation(now, complete => FinishReservation(entry, complete)));
            }
        }

        private void FinishReservation(GrabBudgetLog entry, bool complete)
        {
            lock (ReservationLock)
            {
                _inFlight--;
                try
                {
                    if (complete)
                    {
                        if (_queueService != null && _configService.GrabBudgetMaxActiveQueue > 0)
                        {
                            _awaitingQueueRefresh.Enqueue((Stopwatch.GetTimestamp(), _clock.UtcNow + QueueRefreshGrace));
                        }

                        _repository.Update(new GrabBudgetLog { Id = entry.Id, GrabbedAt = entry.GrabbedAt });
                    }
                    else
                    {
                        _repository.Delete(entry.Id);
                    }
                }
                catch (Exception ex)
                {
                    _logger.Warn(ex, "Could not finish grab budget reservation {0} (started {1:u}).", entry.Id, entry.ReservationStartedAt);
                }
            }
        }

        public void Handle(ApplicationStartedEvent message)
        {
            lock (ReservationLock)
            {
                RecoverUnfinishedReservations();
            }
        }

        private void RecoverUnfinishedReservations()
        {
            if (!_recoveredReservations)
            {
                _repository.DeleteUnfinished();
                _recoveredReservations = true;
            }
        }

        public void Handle(QueueUpdatedEvent message)
        {
            lock (ReservationLock)
            {
                // Incremental queue updates and polls which began before the grab can miss it.
                while (message.ClientPollStarted is { } pollStarted &&
                       _awaitingQueueRefresh.TryPeek(out var completed) && completed.Completion <= pollStarted)
                {
                    _awaitingQueueRefresh.Dequeue();
                }
            }
        }
    }
}
