import js from '@eslint/js';
import globals from 'globals';

export default [
  { ignores: ['dist/**', '.vercel/**'] },
  { files: ['**/*.js'], rules: js.configs.recommended.rules },
  { files: ['src/**/*.js'], languageOptions: { globals: globals.browser } },
  { files: ['api/**/*.js', 'tests/**/*.js', 'eslint.config.js'], languageOptions: { globals: globals.node } },
];
