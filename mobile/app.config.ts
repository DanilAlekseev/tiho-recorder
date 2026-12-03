import type { ExpoConfig } from "expo/config";
const config: ExpoConfig = {
  name: "Тихо",
  slug: "tiho-recorder",
  version: "0.1.0",
  scheme: "tiho",
  orientation: "default",
  userInterfaceStyle: "light",
  ios: {
    bundleIdentifier: "app.tiho.recorder",
    supportsTablet: true,
    infoPlist: {
      NSLocalNetworkUsageDescription:
        "Подключение к твоему домашнему архиву записей.",
      NSAppTransportSecurity: { NSAllowsLocalNetworking: true },
    },
  },
  android: { package: "app.tiho.recorder" },
  web: { bundler: "metro", output: "single" },
  experiments: { baseUrl: "/native-preview" },
  plugins: [
    ["expo-audio", { microphonePermission: false, recordAudioAndroid: false }],
    "expo-document-picker",
    "expo-asset",
    "expo-sharing",
    "expo-secure-store",
    [
      "expo-build-properties",
      { android: { usesCleartextTraffic: process.env.TIHO_HOME_HTTP === "1" } },
    ],
  ],
};
export default config;
