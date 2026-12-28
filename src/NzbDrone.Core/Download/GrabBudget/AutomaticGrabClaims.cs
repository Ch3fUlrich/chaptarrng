using System;
using System.Collections.Generic;
using System.Linq;

namespace NzbDrone.Core.Download.GrabBudget
{
    internal sealed class AutomaticGrabClaims
    {
        private static readonly TimeSpan QueueVisibilityDelay = TimeSpan.FromMinutes(2);
        private readonly Dictionary<Tuple<bool, int>, DateTime> _claims = new();

        public Claim TryClaim(IReadOnlyCollection<Tuple<bool, int>> keys)
        {
            lock (_claims)
            {
                var now = DateTime.UtcNow;
                foreach (var expired in _claims.Where(pair => pair.Value <= now).Select(pair => pair.Key).ToList())
                {
                    _claims.Remove(expired);
                }

                if (keys.Any(_claims.ContainsKey))
                {
                    return null;
                }

                foreach (var key in keys)
                {
                    _claims.Add(key, DateTime.MaxValue);
                }

                return new Claim(this, keys);
            }
        }

        internal sealed class Claim(AutomaticGrabClaims owner, IReadOnlyCollection<Tuple<bool, int>> keys) : IDisposable
        {
            private bool _grabbed;

            public void Complete() => _grabbed = true;

            public void Dispose()
            {
                lock (owner._claims)
                {
                    var expires = DateTime.UtcNow + QueueVisibilityDelay;
                    foreach (var key in keys)
                    {
                        if (_grabbed)
                        {
                            owner._claims[key] = expires;
                        }
                        else
                        {
                            owner._claims.Remove(key);
                        }
                    }
                }
            }
        }
    }
}
