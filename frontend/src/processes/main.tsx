import "@xyflow/react/dist/style.css";
import "./processes.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { currentScheme } from "./useScheme";

// Before the first paint, so a dark page does not flash light.
document.documentElement.dataset.scheme = currentScheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
