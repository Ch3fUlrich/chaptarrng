const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { transformSync } = require('@babel/core');

const propType = () => propType;
propType.isRequired = propType;
const PropTypes = new Proxy({}, { get: () => propType });

class Component {
  constructor(props, context) {
    this.props = props;
    this.context = context;
    this.state = {};
  }
}

function createSelector(...args) {
  const result = args.pop();
  return (state, props) => result(...args.map((selector) => selector(state, props)));
}

function loadCreateMapStateToProps() {
  const filePath = path.join(__dirname, 'AddNewSeriesModalContentConnector.js');
  const { code } = transformSync(fs.readFileSync(filePath, 'utf8'), {
    filename: filePath,
    babelrc: false,
    configFile: false,
    presets: [
      ['@babel/preset-env', { targets: { node: 'current' }, modules: 'commonjs' }],
      '@babel/preset-react'
    ]
  });
  let mapStateToPropsFactory;
  const selectors = new Map([
    ['react', { __esModule: true, default: { Component }, Component }],
    ['react-redux', {
      connect: (mapStateToProps) => {
        mapStateToPropsFactory = mapStateToProps;
        return () => null;
      }
    }],
    ['reselect', { createSelector }],
    ['prop-types', { __esModule: true, default: PropTypes }],
    ['Store/Actions/appActions', { showMessage() {} }],
    ['Store/Actions/searchActions', { setAuthorAddDefault() {} }],
    ['Store/Actions/settingsActions', { fetchRootFolders() {}, saveUISettings() {}, setUISettingsValue() {} }],
    ['Store/Selectors/createDimensionsSelector', { __esModule: true, default: () => (state) => state.dimensions }],
    ['Store/Selectors/createRootFolderDefaultsSelector', { __esModule: true, default: () => (state) => state.rootFolderDefaults }],
    ['Store/Selectors/createSystemStatusSelector', { __esModule: true, default: () => (state) => state.systemStatus }],
    ['Store/Selectors/selectSettings', {
      __esModule: true,
      default: (authorDefaults) => ({
        settings: Object.fromEntries(Object.entries(authorDefaults || {}).map(([key, value]) => [
          key,
          { value, errors: [], warnings: [] }
        ])),
        validationErrors: {},
        validationWarnings: {}
      })
    }],
    ['Utilities/Author/monitorNewItemsOptions', { normalizeMonitorNewItemsOption: (value) => value || 'none' }],
    ['Utilities/Author/monitorOptions', {
      normalizeMonitorOption: (value) => value || 'none',
      resolveMonitorOption: (mode, existingBooks) => mode || existingBooks || 'none'
    }],
    ['Utilities/createAjaxRequest', { __esModule: true, default: () => ({}) }],
    ['Utilities/String/isolateBidiText', { __esModule: true, default: (value) => value }],
    ['Utilities/String/translate', { __esModule: true, default: (value) => value }],
    ['./AddNewSeriesModalContent', { __esModule: true, default: 'AddNewSeriesModalContent' }]
  ]);
  const sandbox = {
    exports: {},
    require(moduleName) {
      return selectors.get(moduleName) || { __esModule: true, default: moduleName };
    }
  };

  vm.runInNewContext(code, sandbox, { filename: filePath });
  return mapStateToPropsFactory;
}

test('null-wrapped monitor and tag defaults inherit root-folder values before reaching the form', () => {
  const mapStateToProps = loadCreateMapStateToProps()();
  const state = {
    dimensions: { isSmallScreen: false },
    search: {
      isAdding: false,
      addError: null,
      authorDefaults: {
        audiobookRootFolderPath: '/audio',
        ebookRootFolderPath: '/ebooks',
        monitor: null,
        monitorNewItems: null,
        tags: null,
        audiobookMonitor: null,
        audiobookMonitored: null,
        audiobookMonitorNewItems: null,
        audiobookTags: null,
        ebookMonitor: null,
        ebookMonitored: null,
        ebookMonitorNewItems: null,
        ebookTags: null
      }
    },
    settings: {
      rootFolders: {
        isPopulated: true,
        isFetching: false,
        items: [
          {
            path: '/audio',
            audiobookMonitorExistingMode: 'all',
            audiobookMonitored: false,
            audiobookMonitorNewItems: 'all',
            audiobookTags: [11, 12]
          },
          {
            path: '/ebooks',
            ebookMonitorExistingMode: 'wanted',
            ebookMonitored: true,
            ebookMonitorNewItems: 'wanted',
            ebookTags: [21]
          }
        ]
      },
      qualityProfiles: { isPopulated: false, items: [] },
      metadataProfiles: { isPopulated: false, items: [] },
      ui: { item: null, isSaving: false, saveError: null }
    },
    rootFolderDefaults: {
      audiobookRootFolderPath: '/audio',
      ebookRootFolderPath: '/ebooks'
    },
    systemStatus: { isWindows: false }
  };

  const props = mapStateToProps(state);

  assert.equal(props.audiobookMonitor.value, 'all');
  assert.equal(props.audiobookMonitored.value, false);
  assert.equal(props.audiobookMonitorNewItems.value, 'all');
  assert.deepEqual(Array.from(props.audiobookTags.value), [11, 12]);
  assert.equal(props.ebookMonitor.value, 'wanted');
  assert.equal(props.ebookMonitored.value, true);
  assert.equal(props.ebookMonitorNewItems.value, 'wanted');
  assert.deepEqual(Array.from(props.ebookTags.value), [21]);
  assert.deepEqual(Array.from(props.tags.value), []);
});

test('null per-format tags become arrays when no root-folder tag default exists', () => {
  const mapStateToProps = loadCreateMapStateToProps()();
  const state = {
    dimensions: { isSmallScreen: false },
    search: { isAdding: false, addError: null, authorDefaults: { audiobookTags: null, ebookTags: null } },
    settings: {
      rootFolders: { isPopulated: false, isFetching: false, items: [] },
      qualityProfiles: { isPopulated: false, items: [] },
      metadataProfiles: { isPopulated: false, items: [] },
      ui: { item: null, isSaving: false, saveError: null }
    },
    rootFolderDefaults: {},
    systemStatus: { isWindows: false }
  };

  const props = mapStateToProps(state);

  assert.deepEqual(Array.from(props.audiobookTags.value), []);
  assert.deepEqual(Array.from(props.ebookTags.value), []);
});
