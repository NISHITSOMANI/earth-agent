import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import { App } from "./App";
import { AuthProvider } from "./lib/auth";
import { WakeProvider } from "./lib/wake";
import "@fontsource-variable/inter";
import "./styles.css";

const root = document.getElementById("root");
if (root === null) throw new Error("index.html is missing #root");

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <WakeProvider>
        <AuthProvider>
          <App />
        </AuthProvider>
      </WakeProvider>
    </BrowserRouter>
  </StrictMode>,
);
