export function readingPlan(books, plan) {
  const ids = books.map((b) => b.foreignBookId);
  const rows = books
    .map((book) => {
      const id = book.foreignBookId;
      const key =
        id && ids.indexOf(id) === ids.lastIndexOf(id) ? 'work/' + id : null;
      const record = key ? plan.entries?.[key] || {} : {};
      const position = String(book.position || '').trim();
      const order = record.order || position;
      const changed =
        record.snapshot &&
        record.snapshot !== JSON.stringify([book.title, position]);
      return {
        ...book,
        key,
        record,
        changed,
        position,
        order: order && Number.isFinite(+order) ? +order : null
      };
    })
    .sort((a, b) => (a.order ?? Infinity) - (b.order ?? Infinity));
  const relevant = rows.filter((r) => r.record.status !== 'skip');
  const gaps = [];
  const next = [];
  let stop = plan.paused ? 'Paused' : '';
  for (const r of relevant) {
    const status = r.record.status;
    if (r.key && !r.changed && ['partial', 'missing'].includes(status))
      gaps.push(r);
    if (stop || status === 'finished' || next.length >= (plan.buffer || 1))
      continue;
    if (
      !r.key ||
      r.changed ||
      r.order === null ||
      relevant.some((o) => o !== r && o.order === r.order) ||
      !status
    ) {
      stop = 'Check the order and coverage of ' + r.title;
      continue;
    }
    next.push(r);
  }
  return { rows, gaps, next, stop };
}
export function sharePlan(rows, format, language) {
  return JSON.stringify({
    schema: 'ng-books-v1',
    format,
    language,
    works: rows
      .filter((r) => ['partial', 'missing'].includes(r.record.status))
      .map((r) => ({ id: r.foreignBookId, title: r.title }))
  });
}
