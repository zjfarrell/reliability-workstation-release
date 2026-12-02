// ESLint for the React workstation, its Node server and the shared FMEA domain.
// Recommended rules, React hook rules, and the type-aware rules that catch real defects: unhandled or
// misused promises and awaiting non-promises. The no-unsafe-* family is left off because request bodies are
// validated by hand at each route rather than typed.
import js from '@eslint/js';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';

export default tseslint.config(
  {ignores: ['dist/**', 'node_modules/**', 'mutants/**', 'quality-results/**', '.venv/**', 'output/**', '**/*.js', '!eslint.config.js']},
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      parserOptions: {projectService: true, tsconfigRootDir: import.meta.dirname},
      globals: {...globals.browser, ...globals.node},
    },
    plugins: {'react-hooks': reactHooks},
    rules: {
      // The classic hook rules. The plugin's React Compiler rules are for apps compiled with it; this one is not.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      '@typescript-eslint/no-floating-promises': ['error', {allowForKnownSafeCalls: [{from: 'package', package: 'node:test', name: ['test', 'it', 'describe', 'suite']}]}],
      '@typescript-eslint/no-misused-promises': ['error', {checksVoidReturn: {attributes: false}}],
      '@typescript-eslint/await-thenable': 'error',
      '@typescript-eslint/no-unused-vars': ['error', {argsIgnorePattern: '^_', varsIgnorePattern: '^_', destructuredArrayIgnorePattern: '^_', ignoreRestSiblings: true, caughtErrors: 'none'}],
      '@typescript-eslint/no-explicit-any': 'error',
      'no-empty': ['error', {allowEmptyCatch: true}],
    },
  },
  {
    files: ['tests/**/*.ts'],
    rules: {'@typescript-eslint/no-non-null-assertion': 'off'},
  },
);
