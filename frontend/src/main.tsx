import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { MantineProvider } from "@mantine/core";
import "@mantine/core/styles.css";
import "@fontsource-variable/unbounded";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { theme } from "./theme";

const root = createRoot(document.getElementById("root")!);
const isAdmin = location.pathname.replace(/\/+$/, "") === "/admin";

// Each page loads only its own code.
const page = isAdmin
  ? import("./admin/AdminApp").then((m) => m.AdminApp)
  : import("./radio/RadioPage").then((m) => m.RadioPage);

page.then((Page) =>
  root.render(
    <StrictMode>
      <MantineProvider theme={theme} forceColorScheme="dark">
        <Page />
      </MantineProvider>
    </StrictMode>,
  ),
);
