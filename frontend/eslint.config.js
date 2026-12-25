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
      // Without a dependency list the listener is removed and added again on every render, and loses a key press in between (#212).
      // Not found: a listener added through a helper, and a list whose callback prop is new on every render.
      "no-restricted-syntax": [
        "error",
        {
          selector: "CallExpression:matches([callee.name=/^use(Layout)?Effect$/], [callee.property.name=/^use(Layout)?Effect$/])[arguments.length=1] CallExpression:matches([callee.name='addEventListener'], [callee.property.name='addEventListener'])",
          message: "Give this effect a dependency list: it adds its listener again on every render (#212).",
        },
      ],
    },
  },
);
