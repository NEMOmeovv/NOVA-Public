import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const platform = String(process.argv[2] || "all").toLowerCase();
const allowed = new Set(["all", "android", "ios"]);
if (!allowed.has(platform)) {
  throw new Error("Usage: node scripts/install-device-certs.mjs [all|android|ios]");
}

function copyRequired(source, target, label) {
  if (!fs.existsSync(source)) {
    throw new Error(`Missing ${label} certificate: ${source}`);
  }
  fs.mkdirSync(path.dirname(target), {recursive: true});
  fs.copyFileSync(source, target);
}

if (platform === "all" || platform === "android") {
  copyRequired(
    path.join(root, "secure", "android_client.p12"),
    path.join(root, "android", "app", "src", "main", "res", "raw", "nova_client_android.p12"),
    "Android",
  );
}

if (platform === "all" || platform === "ios") {
  copyRequired(
    path.join(root, "secure", "ios_client.p12"),
    path.join(root, "ios", "App", "App", "ios_client.p12"),
    "iOS",
  );
}

console.log(`NOVA device certificate installed: ${platform}`);
