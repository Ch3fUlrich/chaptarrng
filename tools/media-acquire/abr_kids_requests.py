"""Plan and submit audiobook requests from Audible series in ABR."""

from collections import Counter
from http.client import HTTPException
import json
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from abr_kids_series import belongs, queries_for, tokens
from book_requests_bridge import abr_request


PAGE_SIZE = 50
TRANSPORT_ERRORS = (OSError, HTTPException)
REQUEST_ERRORS = (*TRANSPORT_ERRORS, ValueError)


def describe(error):
    """Report the failure class without logging transport details or credentials."""
    if isinstance(error, HTTPError):
        return f"HTTP {error.code}"
    return type(error).__name__


class Requests:
    """The Audible search and ABR request endpoints over the shared bearer transport."""

    def __init__(self, base_url, key):
        self.base_url = base_url
        self.key = key
        self.unclear_asins = set()

    def request(self, method, path, *, timeout):
        """Decode a response, allowing a bodyless successful POST."""
        with abr_request(self.base_url, self.key, method, path, timeout=timeout) as response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None

    def existing(self, timeout=90):
        """Read the entire existing list before making additions."""
        _, records = self.request("GET", "/api/requests?filter=all", timeout=timeout)
        if not isinstance(records, list) or any(
            not isinstance(row, dict) or
            (row.get("book") is not None and not isinstance(row["book"], dict))
            for row in records
        ):
            raise ValueError("invalid ABR request list")
        return [row.get("book") or {} for row in records]

    def search(self, query, region, page):
        """Retry transient search failures and report exhausted pages separately."""
        params = urlencode(dict(q=query, region=region, num_results=PAGE_SIZE, page=page))
        for attempt in range(3):
            try:
                _, rows = self.request("GET", f"/api/search?{params}", timeout=45)
                if rows is not None and (not isinstance(rows, list) or any(
                    not isinstance(row, dict) or not isinstance(row.get("book", row), dict)
                    for row in rows
                )):
                    raise ValueError("invalid ABR search list")
                return rows or [], ""
            except REQUEST_ERRORS as error:
                if attempt == 2:
                    return None, describe(error)
                time.sleep(2.0 * (attempt + 1))

    def post(self, asin, region, title, counters):
        """Reconcile transport failures with ABR and retain the HTTP 500 retry."""
        if asin in self.unclear_asins:
            return False
        path = f"/api/requests/{quote(asin, safe='')}?{urlencode({'region': region})}"
        for attempt in range(2):
            try:
                status, _ = self.request("POST", path, timeout=45)
                if status in (200, 201):
                    return True
                failure = f"HTTP{status}"
            except HTTPError as error:
                if error.code == 409:
                    if attempt:
                        return True
                    counters["dup_req"] += 1
                    return False
                if error.code == 500 and not attempt:
                    time.sleep(1.0)
                    continue
                failure = f"ERR{error.code}"
            except TRANSPORT_ERRORS as error:
                try:
                    landed = any(book.get("asin") == asin for book in self.existing())
                except REQUEST_ERRORS:
                    landed = None
                if landed:
                    return True
                if landed is False and not attempt:
                    time.sleep(1.0)
                    continue
                self.unclear_asins.add(asin)
                failure = f"UNCLEAR {describe(error)} asin={asin}"
            except ValueError as error:
                failure = f"ERR {describe(error)}"
            counters["err"] += 1
            print(f"  ADD-{failure} {title[:44]}", flush=True)
            return False


def catalogue(client, row, cap, args, counts):
    """Page and deduplicate search hits in store order until there are enough choices."""
    found = {}
    author = row.author_gate(args.lang)
    for query in queries_for(row.series, cap, args.lang):
        if len(found) >= cap * 2:
            break
        for page in range(args.pages):
            records, error = client.search(query, args.region, page)
            if records is None:
                counts["searcherr"] += 1
                print(f"  SEARCHERR [{row.series[:28]}] {query[:32]} p{page}: {error}", flush=True)
                break
            counts["pages"] += 1
            for record in records:
                book = record.get("book", record)
                asin = book.get("asin")
                if asin and asin not in found and belongs(
                    row.series, book, args.lang, author, min_runtime=args.min_runtime
                ):
                    found[asin] = book
            time.sleep(args.sleep)
            if len(records) < PAGE_SIZE or len(found) >= cap * 2:
                break
    return found


def present_match(signature, present):
    """Require at least two tokens and 75% coverage for local shelf matches."""
    return len(signature) >= 2 and any(len(signature & s) / len(signature) >= 0.75 for s in present)


def run_series(client, rows, args, present, requests, log):
    """Apply the request and disk dedupe gates, limits, and optional append log."""
    req_asins = {book["asin"] for book in requests if book.get("asin")}
    req_sigs = [tokens(book["title"]) for book in requests if book.get("title")]
    print(f"already present ({args.lang.upper()} libs): {len(present)} folders | already requested "
          f"in ABR: {len(req_asins)} asins", flush=True)
    counts = Counter()
    for row in rows:
        series, cap = row.series, args.per_series or row.cap
        if args.limit and counts["added"] >= args.limit:
            print("LIMIT reached; stopping", flush=True)
            break
        found = catalogue(client, row, cap, args, counts)
        counts["seen"] += len(found)
        added_here = 0
        for asin, book in found.items():
            if added_here >= cap or (args.limit and counts["added"] >= args.limit):
                break
            title, subtitle = book.get("title") or "", book.get("subtitle") or ""
            full = f"{title} {subtitle}".strip()
            signature = tokens(full)
            if asin in req_asins:
                counts["dup_req"] += 1
                continue
            if present_match(signature, present):
                counts["dup_present"] += 1
                continue
            if signature and any(len(signature & s) / len(signature) >= 0.85 for s in req_sigs):
                counts["dup_req"] += 1
                continue
            if not args.apply or client.post(asin, args.region, full, counts):
                counts["added"] += 1
                added_here += 1
                req_asins.add(asin)
                req_sigs.append(signature)
                if log:
                    log.write(f"{asin}\t{series}\t{title}\t{subtitle}\n")
                    log.flush()
                action = "ADDED" if args.apply else "WOULD-ADD"
                print(f"{action} [{series[:24]}] {full[:52]} (asin={asin})", flush=True)
            if args.apply:
                time.sleep(args.sleep)
        print(f"= {series[:34]}: matched={len(found)} added={added_here} "
              f"(cap {cap}) | running total added={counts['added']}", flush=True)
    print(f"\nDONE series={len(rows)} pages_fetched={counts['pages']} episodes_matched={counts['seen']} "
          f"added={counts['added']} skip_requested={counts['dup_req']} skip_present={counts['dup_present']} "
          f"errors={counts['err']} search_errors={counts['searcherr']}", flush=True)
