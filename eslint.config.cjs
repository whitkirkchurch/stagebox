// ESLint flat config (CommonJS so pre-commit's NODE_PATH resolves the plugins).
const js = require('@eslint/js');
const globals = require('globals');

module.exports = [
  {
    ignores: ['enclosure/**', '.venv/**', 'node_modules/**'],
  },
  js.configs.recommended,
  {
    files: ['scripts/**/*.mjs'],
    languageOptions: {
      sourceType: 'module',
      globals: globals.node,
    },
  },
  {
    // Node scripts that also pass functions into the browser via page.evaluate().
    files: ['tests/**/*.mjs'],
    languageOptions: {
      sourceType: 'module',
      globals: { ...globals.node, ...globals.browser },
    },
  },
  {
    files: ['eslint.config.cjs', 'scripts/**/*.cjs', 'tests/**/*.cjs'],
    languageOptions: {
      sourceType: 'commonjs',
      globals: globals.node,
    },
  },
  {
    files: ['src/stagebox/static/*.js'],
    languageOptions: { sourceType: 'module', globals: globals.browser },
  },
  {
    // QLC+ RGB matrix scripts run in QLC's ES5 QJSEngine sandbox.
    files: ['files/qlcplus/rgbscripts/*.js'],
    languageOptions: {
      ecmaVersion: 5,
      sourceType: 'script',
    },
  },
];
