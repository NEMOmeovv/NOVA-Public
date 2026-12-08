import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const localPath = process.env.NOVA_MOBILE_CONFIG
  ? path.resolve(process.env.NOVA_MOBILE_CONFIG)
  : path.join(root, "config", "mobile.local.json");

let local = {};
if (fs.existsSync(localPath)) {
  local = JSON.parse(fs.readFileSync(localPath, "utf8"));
}

const serverUrl = String(
  process.env.NOVA_MOBILE_SERVER_URL || local.server_url || "",
).trim();

if (!serverUrl) {
  throw new Error(
    "NOVA mobile server URL is not configured. " +
    "Copy config/mobile.example.json to config/mobile.local.json.",
  );
}

const parsed = new URL(serverUrl);
if (parsed.protocol !== "https:") {
  throw new Error("NOVA mobile production server must use HTTPS.");
}

const capacitor = {
  appId: "com.nemomeovv.nova",
  appName: "NOVA",
  webDir: "www",
  server: {
    url: parsed.toString().replace(/\/$/, ""),
    cleartext: false,
    allowNavigation: [parsed.hostname],
    errorPath: "error.html",
  },
  android: {
    allowMixedContent: false,
  },
  ios: {
    appendUserAgent: "NOVA-iOS",
  },
};

const output = path.join(root, "capacitor.config.json");
fs.writeFileSync(output, JSON.stringify(capacitor, null, 2) + "\n", "utf8");

console.log(`NOVA mobile config: ${capacitor.server.url}`);
