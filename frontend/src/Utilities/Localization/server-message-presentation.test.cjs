const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');
const matching = require('./server-message-match.cjs');
const records = require('./server-messages.json');

function loadPresenter(translations) {
  const file = path.resolve(__dirname, '../String/translateServerMessage.js');
  const bidiHelperFile = path.resolve(__dirname, '../String/isolateBidiText.js');
  const { code: bidiHelperCode } = transformSync(fs.readFileSync(bidiHelperFile, 'utf8'), {
    filename: bidiHelperFile, babelrc: false, configFile: false,
    plugins: ['@babel/plugin-transform-modules-commonjs']
  });
  const bidiHelperSandbox = { exports: {} };
  vm.runInNewContext(bidiHelperCode, bidiHelperSandbox, { filename: bidiHelperFile });
  const isolateBidiText = bidiHelperSandbox.exports.default;
  const { code } = transformSync(fs.readFileSync(file, 'utf8'), {
    filename: file, babelrc: false, configFile: false,
    plugins: ['@babel/plugin-transform-modules-commonjs']
  });
  const sandbox = {
    exports: {},
    require(name) {
      if (name.endsWith('server-message-match.cjs')) {
        return matching;
      }
      if (name.endsWith('server-messages.json')) {
        return records;
      }
      if (name === 'Utilities/String/isolateBidiText') {
        return isolateBidiText;
      }
      if (name === 'Utilities/String/translate') {
        return {
          translateWithFallback(id, source, tokens) {
            return (translations[id] || source).replace(/\{([^{}]+)\}/g,
              (literal, key) => (Object.hasOwn(tokens, key) ? tokens[key] : literal));
          }
        };
      }
      throw new Error(`Unexpected presenter dependency: ${name}`);
    }
  };
  vm.runInNewContext(code, sandbox, { filename: file });
  return {
    present: sandbox.exports.default,
    presentById: sandbox.exports.translateServerMessageById,
    isolateBidiText
  };
}

test('real expanded state/path errors traverse the presentation helper and preserve data', () => {
  const { present } = loadPresenter({
    'server.message.m0a3d9d1876f5': 'حالة تنزيل غير معروفة: {value0}',
    'server.message.mc78af077e86e': 'يجب ألا يكون داخل المسار {value0}'
  });
  assert.equal(present('Unknown download state: pausedUP'), 'حالة تنزيل غير معروفة: \u2068pausedUP\u2069');
  const folder = '/opt/Book 01 - كتاب/{id}';
  assert.equal(present(`Must not be a descendant of '${folder}'`), `يجب ألا يكون داخل المسار \u2068${folder}\u2069`);
  assert.equal(present('A provider wrote arbitrary exception text'), 'A provider wrote arbitrary exception text');
});

test('literal Hardcover ID examples are never interpreted as dynamic placeholders', () => {
  const { present } = loadPresenter({
    'server.message.m50abcbe9b4b1': 'المعرّف المدعوم هو hc:{id}'
  });
  assert.equal(present('Only Hardcover series IDs are currently supported (expected hc:{id})'), 'المعرّف المدعوم هو hc:{id}');
});

test('presentation isolation preserves the complete mixed-script capture and the original stored message', () => {
  const { present } = loadPresenter({ 'server.message.m064135c5401a': 'المسار {value0} غير موجود' });
  const pathValue = '/mnt/Book 01 - كتاب [QA]/file.epub';
  const stored = { message: `Path '${pathValue}' does not exist` };
  const original = stored.message;
  assert.equal(present(stored.message), `المسار \u2068${pathValue}\u2069 غير موجود`);
  assert.equal(stored.message, original);
  assert.deepEqual(matching.matchServerMessage(stored.message, matching.compileServerMessageMatchers(records)).tokens, {
    value0: pathValue
  });
});

test('shared presentation helpers do not add nested isolation to an English fallback message', () => {
  const { present } = loadPresenter({});
  const raw = 'Path \'/books/Book 01 - كتاب\' does not exist';
  const once = present(raw);
  assert.equal(once, 'Path \'\u2068/books/Book 01 - كتاب\u2069\' does not exist');
  assert.equal(present(once), once);
});

test('new notification/grab/detail presentation resolves synthetic Arabic without changing stored data', () => {
  const source = 'This torrent is already present in {value0} as \'{value1}\'.';
  const record = records.find((entry) => entry.source === source);
  const { present } = loadPresenter({ [record.id]: 'موجود في {value0}: {value1}' });
  const client = 'client/{value1}/العربية';
  const title = '/books/Book (2026)';
  const stored = { message: `This torrent is already present in ${client} as '${title}'.` };
  const original = JSON.stringify(stored);
  assert.equal(present(stored.message), `موجود في \u2068${client}\u2069: \u2068${title}\u2069`);
  assert.equal(JSON.stringify(stored), original);
  assert.equal(present('Downloading'), 'Downloading');
});

test('display-only message values cannot close or bypass their directional isolate', () => {
  const { present, presentById, isolateBidiText } = loadPresenter({
    'server.message.m064135c5401a': 'المسار {value0} غير موجود'
  });
  const embeddedControls = 'Book\u2069\u202Eapproved\u202C\u206B';
  const preIsolatedControls = '\u2068Book\u2069\u202Eapproved\u202C\u2069';
  const expected = 'المسار \u2068Bookapproved\u2069 غير موجود';
  const stored = { message: `Path '${embeddedControls}' does not exist` };
  const original = stored.message;

  assert.equal(present(stored.message), expected);
  assert.equal(presentById('server.message.m064135c5401a', { value0: preIsolatedControls }), expected);
  assert.equal(isolateBidiText(embeddedControls), '\u2068Bookapproved\u2069');
  assert.equal(stored.message, original);
});

test('Soulseek server-message IDs and parameters emitted by C# resolve in both catalogs', () => {
  const core = path.resolve(__dirname, '../../../../src/NzbDrone.Core');
  const readCatalog = (locale) => JSON.parse(fs.readFileSync(path.join(core, 'Localization/Core', `${locale}.json`), 'utf8'));
  const english = readCatalog('en');
  const german = readCatalog('de');
  const { presentById } = loadPresenter(german);
  const sources = ['Soulseek', 'Download/Clients/Slskd', 'Indexers/Soulseek'];
  const emitted = new Set();

  for (const directory of sources) {
    const files = fs.readdirSync(path.join(core, directory), { recursive: true });

    for (const file of files.filter((entry) => entry.endsWith('.cs'))) {
      const source = fs.readFileSync(path.join(core, directory, file), 'utf8');

      for (const [, id, parameterObject = ''] of source.matchAll(/"(server\.message\.[\w.]+)"(?:\s*,\s*new\s*\{([^}]+)\})?/g)) {
        const record = records.find((entry) => entry.id === id);
        assert.ok(record, id);
        assert.equal(english[id], record.source, id);
        assert.equal(typeof german[id], 'string', id);
        const parameters = Object.fromEntries([...parameterObject.matchAll(/\b(\w+)\s*=/g)]
          .map(([, name]) => [name, `fixture-${name}`]));

        assert.deepEqual(Object.keys(parameters).sort(), record.parameters.map(({ name }) => name).sort(), id);
        const expected = german[id].replace(/\{(value\d+)\}/g, (_, name) => `\u2068${parameters[name]}\u2069`);
        assert.equal(presentById(id, parameters), expected, id);
        emitted.add(id);
      }
    }
  }

  assert.equal(emitted.size, 8);
});

test('missing download client messages translate Soulseek alongside other alternate protocols', () => {
  const { present } = loadPresenter({
    'server.message.m7842e5a82f2c': 'Kein {value0}-Client. {value1} {value2}-Client hinzufügen.',
    'server.message.mae71772271ad': '{value0} aktivierte {value1}-Clients gefunden.'
  });
  const result = present('No enabled usenet download client is configured. Found 1 enabled torrent client(s). Found 2 enabled soulseek client(s). Add and enable a usenet-capable download client, then retry.');

  assert.equal(result.replace(/[\u2068\u2069]/g, ''), 'Kein usenet-Client. 1 aktivierte torrent-Clients gefunden. 2 aktivierte soulseek-Clients gefunden. usenet-Client hinzufügen.');
});
