import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const mobileRoot = path.resolve(here, "..");
const repoRoot = path.resolve(mobileRoot, "..");
const manifestPath = path.join(repoRoot, "release", "manifest.json");

const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const version = String(manifest.version || "").trim();
if (!version) throw new Error("release/manifest.json has no product version.");

const baseMatch = version.match(/^(\d+)\.(\d+)\.(\d+)/);
if (!baseMatch) throw new Error(`Invalid NOVA product version: ${version}`);
const marketingVersion = `${baseMatch[1]}.${baseMatch[2]}.${baseMatch[3]}`;

const androidBuild = Number(manifest.builds?.android?.build);
const iosBuild = Number(manifest.builds?.["ios-ipados"]?.build);
if (!Number.isInteger(androidBuild) || androidBuild < 1) {
  throw new Error("Android build number is invalid.");
}
if (!Number.isInteger(iosBuild) || iosBuild < 1) {
  throw new Error("iOS build number is invalid.");
}

const gradlePath = path.join(mobileRoot, "android", "app", "build.gradle");
let gradle = fs.readFileSync(gradlePath, "utf8");
gradle = gradle.replace(/versionCode\s+\d+/, `versionCode ${androidBuild}`);
gradle = gradle.replace(/versionName\s+"[^"]+"/, `versionName "${version}"`);
fs.writeFileSync(gradlePath, gradle, "utf8");

const pbxPath = path.join(
  mobileRoot,
  "ios",
  "App",
  "App.xcodeproj",
  "project.pbxproj",
);
let pbx = fs.readFileSync(pbxPath, "utf8");
pbx = pbx.replace(
  /CURRENT_PROJECT_VERSION = \d+;/g,
  `CURRENT_PROJECT_VERSION = ${iosBuild};`,
);
pbx = pbx.replace(
  /MARKETING_VERSION = [^;]+;/g,
  `MARKETING_VERSION = ${marketingVersion};`,
);
fs.writeFileSync(pbxPath, pbx, "utf8");

for (const filename of ["package.json", "package-lock.json"]) {
  const filePath = path.join(mobileRoot, filename);
  if (!fs.existsSync(filePath)) continue;
  const data = JSON.parse(fs.readFileSync(filePath, "utf8"));
  data.version = version;
  if (data.packages?.[""]) data.packages[""].version = version;
  fs.writeFileSync(filePath, JSON.stringify(data, null, 2) + "\n", "utf8");
}

console.log(
  `NOVA ${version} · Android build ${androidBuild} · iOS build ${iosBuild}`,
);
