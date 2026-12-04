// React's hook rules and the typescript-eslint recommended rules; no style
// preset (formatting is not checked). `npm run lint` fails on warnings too.
import { defineConfig } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default defineConfig(
  { ignores: ["dist", "test-results", "playwright-report"] },
  tseslint.configs.recommended,
  reactHooks.configs.flat.recommended,
  {
    rules: {
      // Same as tsc's noUnusedLocals: a name destructured only to leave it out of `...rest` is used.
      "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }],
      // These two report where the React Compiler would skip a component; this app does not run it.
      "react-hooks/incompatible-library": "off",
      "react-hooks/preserve-manual-memoization": "off",
    },
  },
);
