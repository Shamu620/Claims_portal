// JS lint for the app's own scripts (vendor files are excluded).
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["**/vendor/**", "**/dist/**", "node_modules/**"] },
  js.configs.recommended,
  {
    files: ["**/*.js"],
    languageOptions: { ecmaVersion: 2022, sourceType: "script", globals: { ...globals.browser, htmx: "readonly" } },
    rules: {
      "no-unused-vars": ["error", { args: "none", caughtErrors: "none" }],
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      // Never build HTML from data: textContent / DOM APIs only.
      "no-restricted-properties": ["error",
        { property: "innerHTML", message: "Use textContent or DOM APIs; innerHTML with data is an XSS risk." },
        { property: "outerHTML", message: "Use DOM APIs instead of outerHTML." }],
      "no-restricted-syntax": ["error",
        { selector: "CallExpression[callee.property.name='insertAdjacentHTML']", message: "Use DOM APIs." },
        { selector: "CallExpression[callee.object.name='document'][callee.property.name='write']", message: "No document.write." }],
    },
  },
];
