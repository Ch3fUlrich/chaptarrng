const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

const filePath = path.join(__dirname, 'VirtualTableRow.js');
const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
  filename: filePath,
  babelrc: false,
  configFile: false,
  presets: [
    ['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }],
    '@babel/preset-react'
  ]
});
const loadedModule = { exports: {} };
vm.runInNewContext(code, {
  module: loadedModule,
  exports: loadedModule.exports,
  require(name) {
    if (name === 'react') {
      return require('react');
    }
    if (name === 'prop-types') {
      return require('prop-types');
    }
    if (name === './VirtualTableRow.css') {
      return { row: 'tableRow' };
    }
    throw new Error('Unexpected module: ' + name);
  }
}, { filename: filePath });

test('forwards the row ref to the DOM node used by CellMeasurer', () => {
  const VirtualTableRow = loadedModule.exports.default;
  const ref = { current: null };
  const row = VirtualTableRow.render({
    className: 'tableRow',
    style: { height: 48 },
    children: 'Author'
  }, ref);

  assert.equal(row.type, 'div');
  assert.equal(row.ref, ref);
  assert.equal(row.props.style.height, 48);
});
