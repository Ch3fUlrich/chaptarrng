const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

const propType = () => propType;
propType.isRequired = propType;
propType.arrayOf = () => propType;
const PropTypes = new Proxy({}, { get: () => propType });

class Component {
  constructor(props, context) {
    this.props = props;
    this.context = context;
    this.state = {};
  }
}

const React = {
  Component,
  createElement(type, props, ...children) {
    return { type, props: { ...props, children: children.length === 1 ? children[0] : children } };
  }
};

function loadComponent() {
  const filePath = path.join(__dirname, 'AddNewSeriesSearchResult.js');
  const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
    filename: filePath,
    babelrc: false,
    configFile: false,
    presets: [['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }], '@babel/preset-react']
  });
  const styles = new Proxy({}, { get: (_target, key) => key });
  const modules = new Map([
    ['prop-types', { __esModule: true, default: PropTypes }],
    ['react', { __esModule: true, default: React, Component }],
    ['Components/Icon', { __esModule: true, default: 'Icon' }],
    ['Components/Label', { __esModule: true, default: 'Label' }],
    ['Components/Link/Link', { __esModule: true, default: 'Link' }],
    ['Helpers/Props', { icons: { CHECK_CIRCLE: 'CHECK_CIRCLE', EXTERNAL_LINK: 'EXTERNAL_LINK' }, sizes: { LARGE: 'LARGE' } }],
    ['Utilities/String/translate', { __esModule: true, default: (key) => key }],
    ['./AddNewSeriesModal', { __esModule: true, default: 'AddNewSeriesModal' }],
    ['./AddNewSeriesSearchResult.css', { __esModule: true, default: styles }]
  ]);
  const sandbox = {
    exports: {},
    require(moduleName) {
      return modules.get(moduleName) || { __esModule: true, default: moduleName };
    }
  };

  vm.runInNewContext(code, sandbox, { filename: filePath });
  return sandbox.exports.default;
}

function findElements(element, predicate, found = []) {
  if (Array.isArray(element)) {
    element.forEach((child) => findElements(child, predicate, found));
  } else if (element && typeof element === 'object') {
    if (predicate(element)) {
      found.push(element);
    }
    findElements(element.props?.children, predicate, found);
  }
  return found;
}

test('local navigation uses the saved local ID and the external link uses the provider slug', () => {
  const AddNewSeriesSearchResult = loadComponent();
  const component = new AddNewSeriesSearchResult({
    foreignSeriesId: 'hc:29395',
    title: 'The Primal Hunter',
    titleSlug: 'the-primal-hunter',
    localSeriesId: '42',
    localAuthorId: 7,
    mediaType: 'ebook',
    workCount: 18,
    primaryWorkCount: 18,
    images: [{ url: '/cover.jpg' }],
    isExistingSeries: true
  });
  const links = findElements(component.render(), (element) => element.type === 'Link');
  const destinations = links.map((link) => link.props.to).filter(Boolean);
  const parsedDestinations = destinations.flatMap((destination) => {
    try {
      return [new URL(destination)];
    } catch {
      return [];
    }
  });

  assert.equal(destinations.includes('/author/7?tab=series&seriesId=42&mediaType=ebook'), true);
  assert.equal(parsedDestinations.some((destination) =>
    destination.protocol === 'https:' &&
    destination.hostname === 'hardcover.app' &&
    destination.pathname === '/series/the-primal-hunter'), true);
  assert.equal(parsedDestinations.some((destination) =>
    destination.protocol === 'https:' &&
    destination.hostname === 'hardcover.app' &&
    destination.pathname === '/series/hc:29395'), false);
});

test('existing series without one local author keeps the local series detail route', () => {
  const AddNewSeriesSearchResult = loadComponent();
  const component = new AddNewSeriesSearchResult({
    title: 'Shared Series',
    localSeriesId: '42',
    isExistingSeries: true
  });
  const links = findElements(component.render(), (element) => element.type === 'Link');

  assert.equal(links.some((link) => link.props.to === '/series/42'), true);
});
