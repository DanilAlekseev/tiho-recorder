import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
process.chdir(fileURLToPath(new URL("..", import.meta.url)));
function fail(message) {
  console.error(message);
  process.exit(1);
}
if (spawnSync("java", ["-version"], { stdio: "ignore" }).status !== 0)
  fail("Нужны JDK 17+ и Android SDK. См. mobile/README.md.");
if (!process.env.ANDROID_HOME && !process.env.ANDROID_SDK_ROOT)
  fail("Укажи ANDROID_HOME с установленным Android SDK.");
for (const key of [
  "TIHO_KEYSTORE",
  "TIHO_KEY_ALIAS",
  "TIHO_STORE_PASSWORD",
  "TIHO_KEY_PASSWORD",
])
  if (!process.env[key])
    fail(
      `Для подписанного release APK укажи ${key}. Пароли не сохраняются в проекте.`,
    );
if (!existsSync(process.env.TIHO_KEYSTORE))
  fail("Файл TIHO_KEYSTORE не найден.");
function run(cmd, args) {
  const v = spawnSync(cmd, args, { stdio: "inherit", env: process.env });
  if (v.status !== 0) process.exit(v.status || 1);
}
run("npx", ["expo", "prebuild", "--platform", "android", "--no-install"]);
mkdirSync("build", { recursive: true });
const init = resolve("build/tiho-signing.gradle");
writeFileSync(
  init,
  `allprojects { p ->
 p.afterEvaluate {
  if (p.plugins.hasPlugin('com.android.application')) {
   def android = p.extensions.getByName('android')
   def signing = android.signingConfigs.maybeCreate('tihoRelease')
   signing.storeFile = new File(System.getenv('TIHO_KEYSTORE'))
   signing.storePassword = System.getenv('TIHO_STORE_PASSWORD')
   signing.keyAlias = System.getenv('TIHO_KEY_ALIAS')
   signing.keyPassword = System.getenv('TIHO_KEY_PASSWORD')
   android.buildTypes.getByName('release').signingConfig = signing
  }
 }
}
`,
);
run("android/gradlew", [
  "-p",
  "android",
  "--init-script",
  init,
  "assembleRelease",
]);
console.log("Готово: android/app/build/outputs/apk/release/app-release.apk");
