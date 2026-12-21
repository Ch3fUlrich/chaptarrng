const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

function loadHelper() {
  const filePath = path.join(__dirname, 'getSeriesFocusState.js');
  const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
    filename: filePath,
    babelrc: false,
    configFile: false,
    presets: [['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }]]
  });
  const sandbox = { exports: {}, module: { exports: {} } };

  vm.runInNewContext(code, sandbox, { filename: filePath });
  return sandbox.exports.default;
}

test('focused series is expanded and other series remain collapsed', () => {
  const getSeriesFocusState = loadHelper();
  const result = getSeriesFocusState([
    { id: 42, title: 'Focused' },
    { id: 43, title: 'Other' }
  ], { expandedState: {}, allExpanded: false, allCollapsed: false }, '42');

  assert.equal(result.expandedState[42], true);
  assert.equal(result.expandedState[43], false);
  assert.equal(result.allExpanded, false);
  assert.equal(result.allCollapsed, false);
});

test('focused series lookup accepts the local series ID and preserves existing expansion', () => {
  const getSeriesFocusState = loadHelper();
  const result = getSeriesFocusState([
    { id: 42, title: 'Focused', localSeriesId: '900' },
    { id: 43, title: 'Other' }
  ], { expandedState: { 43: true }, allExpanded: false, allCollapsed: false }, '900');

  assert.equal(result.expandedState[42], true);
  assert.equal(result.expandedState[43], true);
  assert.equal(result.allExpanded, true);
  assert.equal(result.allCollapsed, false);
});

test('unknown focus does not change expansion state', () => {
  const getSeriesFocusState = loadHelper();
  assert.equal(getSeriesFocusState([
    { id: 42, title: 'Focused' }
  ], { expandedState: {}, allExpanded: false, allCollapsed: true }, '999'), null);
});
