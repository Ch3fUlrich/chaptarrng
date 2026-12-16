import PropTypes from 'prop-types';
import React, { useState } from 'react';
import { readingPlan, sharePlan } from './readingPlan';

function SeriesPlan({ books, series, format }) {
  const key = 'reading-plan/' + series + '/' + format;
  const [saved, store] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(key)) || {};
    } catch {
      return {};
    }
  });
  const [lang, choose] = useState(saved.current || 'en');
  const [error, report] = useState('');
  const language = lang.trim().toLowerCase();
  const plan = saved['lang/' + language] || {};
  const { rows, next, gaps, stop } = readingPlan(books, plan);
  function save(update) {
    const state = {
      ...saved,
      current: language,
      ['lang/' + language]: { ...plan, ...update }
    };
    store(state);
    try {
      localStorage.setItem(key, JSON.stringify(state));
      report('');
    } catch {
      report('Could not save on this device.');
    }
  }
  return (
    <section>
      <p>
        My reading order · {format} · saved in this browser. Mark each work
        included in a collection and enter the same collection name for each.
      </p>
      <label>
        Language{' '}
        <input
          maxLength={24}
          value={lang}
          onChange={(e) => choose(e.target.value)}
        />
      </label>
      <label>
        Keep ahead by{' '}
        <select
          value={plan.buffer || 1}
          onChange={(e) => save({ buffer: +e.target.value })}
        >
          {[1, 2, 3, 4, 5].map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>{' '}
        volumes
      </label>
      <label>
        <input
          type="checkbox"
          checked={!!plan.paused}
          onChange={(e) => save({ paused: e.target.checked })}
        />{' '}
        Pause suggestions
      </label>
      {error && <p role="alert">{error}</p>}
      <p aria-live="polite">
        Next up · {next.map((r) => r.title).join(', ') || '—'} {stop}
      </p>
      {rows.map((r, i) => {
        const edit = (patch) =>
          save({
            entries: {
              ...plan.entries,
              [r.key]: {
                ...r.record,
                ...patch,
                snapshot: JSON.stringify([r.title, r.position])
              }
            }
          });
        return (
          <fieldset key={r.key || 'unknown' + i} disabled={!r.key || !language}>
            <legend>
              {r.title} · catalogue {r.position || 'unnumbered'}
            </legend>
            {!r.key && (
              <p>Missing or duplicate work ID. Resolve the identity first.</p>
            )}
            {r.changed && (
              <p>
                Catalogue changed. Previously {r.record.snapshot}.{' '}
                <button type="button" onClick={() => edit({})}>
                  Keep my order
                </button>
              </p>
            )}
            <label>
              My order{' '}
              <input
                type="number"
                step="any"
                value={r.record.order || ''}
                placeholder={r.position}
                onChange={(e) => edit({ order: e.target.value })}
              />
            </label>
            <label>
              Coverage{' '}
              <select
                value={r.record.status || ''}
                onChange={(e) => edit({ status: e.target.value })}
              >
                <option value="">Uncertain</option>
                <option value="full">Complete</option>
                <option value="partial">Partial</option>
                <option value="missing">Missing</option>
                <option value="finished">Finished</option>
                <option value="skip">Skip this entry</option>
              </select>
            </label>
            <label>
              Collection and start chapter{' '}
              <input
                maxLength={200}
                value={r.record.source || ''}
                onChange={(e) => edit({ source: e.target.value })}
              />
            </label>
          </fieldset>
        );
      })}
      {gaps.length > 0 && (
        <details>
          <summary>Fill gaps in SeerrNG · {gaps.length} confirmed</summary>
          <p>
            Copy into this series in SeerrNG. Only work IDs, titles, format and
            language are included.
          </p>
          {next.some((r) => gaps.includes(r)) && (
            <label>
              Just the next gaps{' '}
              <textarea
                readOnly
                onFocus={(e) => e.target.select()}
                value={sharePlan(next, format, language)}
              />
            </label>
          )}
          <label>
            All gaps{' '}
            <textarea
              readOnly
              onFocus={(e) => e.target.select()}
              value={sharePlan(gaps, format, language)}
            />
          </label>
        </details>
      )}
    </section>
  );
}
SeriesPlan.propTypes = {
  books: PropTypes.array.isRequired,
  series: PropTypes.string.isRequired,
  format: PropTypes.string.isRequired
};
export default SeriesPlan;
