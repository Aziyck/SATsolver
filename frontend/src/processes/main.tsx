import "@xyflow/react/dist/style.css";
import "./processes.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import MapPage from "./MapPage";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MapPage />
  </StrictMode>,
);
