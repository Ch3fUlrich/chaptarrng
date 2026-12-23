#!/usr/bin/env node

import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const seerrngRoot = process.env.SEERRNG_SOURCE ?? '/seerrng';
const require = createRequire(join(seerrngRoot, 'package.json'));
const { default: ReadarrAPI } = require(join(seerrngRoot, 'dist/api/servarr/readarr.js'));
const apiUrl = (process.env.CHAPTARR_API_URL ?? 'http://chaptarrng:8789/api/v1').replace(/\/+$/, '');
const serviceKey = process.env.CHAPTARR_SEERR_API_KEY;
const globalKey = process.env.CHAPTARR_GLOBAL_API_KEY;

if (!serviceKey || !globalKey || serviceKey === globalKey) {
  throw new Error('Set distinct CHAPTARR_SEERR_API_KEY and CHAPTARR_GLOBAL_API_KEY values.');
}

for (const [keyName, apiKey] of [['restricted service', serviceKey], ['global', globalKey]]) {
  for (const mediaType of ['ebook', 'audiobook']) {
    const api = new ReadarrAPI({ url: apiUrl, apiKey, mediaType });
    const capabilities = await api.getSeriesWatchCapabilities();
    assert.deepEqual(capabilities, {
      version: 1,
      futureBooks: true,
      providers: ['hc', 'gr'],
    });

    for (const [providerId, expectedIncludeExtras] of [['hc:7654321', false], ['gr:7654321', true]]) {
      const current = await api.getSeriesWatch(providerId);
      assert.equal(current.enabled, false, `${keyName} key should read an absent watch as disabled`);
      assert.equal(current.watchId, null);
      assert.equal(current.includeExtras, expectedIncludeExtras);

      const stopped = await api.setSeriesWatch(providerId, {
        enabled: false,
        includeExtras: expectedIncludeExtras,
        rootFolder: '',
        qualityProfileId: 0,
        metadataProfileId: 0,
        searchForMissing: false,
      });
      assert.equal(stopped.enabled, false);
      assert.equal(stopped.watchId, null, 'stopping an absent watch must not create a persisted import list');
      assert.equal(stopped.includeExtras, expectedIncludeExtras);
    }
  }
}

const restrictedInvalidQuery = await fetch(`${apiUrl}/series/watch/capabilities?unexpected=1`, {
  headers: { 'X-Api-Key': serviceKey },
});
assert.equal(restrictedInvalidQuery.status, 401, 'the service key must not widen the capability route with extra query values');

console.log('SeerrNG series-watch capability, GET, disabled PUT, and restricted-key smoke passed.');
