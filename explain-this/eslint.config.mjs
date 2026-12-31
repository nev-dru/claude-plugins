// Lint for the player's classic scripts (complexity, maintainability and dead code).
const browser = {
  window: "readonly", document: "readonly", localStorage: "readonly", navigator: "readonly", location: "readonly",
  fetch: "readonly", Blob: "readonly", URL: "readonly", KeyboardEvent: "readonly", console: "readonly",
  setTimeout: "readonly", globalThis: "readonly", module: "writable", require: "readonly",
};

export default [
  {
    files: ["player/**/*.js", "player/**/*.cjs"],
    languageOptions: { ecmaVersion: 2022, sourceType: "script", globals: browser },
    rules: {
      // dead code
      "no-unused-vars": ["error", { args: "after-used", caughtErrors: "none" }],
      "no-unreachable": "error",
      "no-undef": "error",
      // complexity
      complexity: ["error", 10],
      "max-depth": ["error", 4],
      "max-nested-callbacks": ["error", 4],
      "max-params": ["error", 7],
      // maintainability
      "max-lines-per-function": ["error", { max: 60, skipBlankLines: true, skipComments: true }],
      "max-statements": ["error", 30, { ignoreTopLevelFunctions: true }],
      eqeqeq: ["error", "smart"],
      "prefer-const": "error",
      "no-var": "error",
    },
  },
  { files: ["player/tests/**"], rules: { "max-lines-per-function": "off", "max-statements": "off" } },
];
