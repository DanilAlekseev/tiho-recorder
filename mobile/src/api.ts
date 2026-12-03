import { Platform } from "react-native";
import * as SecureStore from "expo-secure-store";
import * as Picker from "expo-document-picker";
import * as FS from "expo-file-system/legacy";
export type Task = {
  id: string;
  text: string;
  evidence: string;
  due_hint?: string;
  confirmed: boolean;
};
export type Recording = {
  id: string;
  title: string;
  category: string;
  status: string;
  favorite: boolean;
  deleted_at?: string;
  created_at: string;
  duration?: number;
  peaks: number[];
  transcript?: string;
  error?: string;
  analysis?: {
    summary: string;
    key_points: string[];
    ideas: string[];
    tasks: Task[];
    uncertainties: string[];
  };
};
export type Session = { server: string; token: string };
export const web = Platform.OS === "web";
export const browserServer = () => (web ? globalThis.location.origin : "");
export function serverAddress(value: string) {
  const parsed = new URL(value.trim());
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    parsed.pathname !== "/"
  )
    throw new Error(
      "Введи адрес сервера целиком, например http://192.168.1.100:8767",
    );
  return parsed.origin;
}
export function headers(session: Session): Record<string, string> {
  return web
    ? {}
    : { Authorization: `Bearer ${session.token}`, "X-Tiho-Client": "native" };
}
export async function request<T>(
  session: Session,
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(session.server + path, {
    method,
    credentials: web ? "include" : "omit",
    headers: {
      ...headers(session),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const value = await response.json();
  if (!response.ok) {
    if (response.status === 401)
      throw new Error("Сеанс истёк. Подключи устройство заново.");
    throw new Error(value.error || "Не удалось выполнить действие.");
  }
  return value as T;
}
export async function loadSession(): Promise<Session | null> {
  if (web) return { server: browserServer(), token: "" };
  const value = await SecureStore.getItemAsync("tiho.session");
  if (!value) return null;
  try {
    const s = JSON.parse(value);
    return { server: serverAddress(s.server), token: String(s.token) };
  } catch {
    return null;
  }
}
export async function pair(server: string, code: string): Promise<Session> {
  const session = {
    server: web ? browserServer() : serverAddress(server),
    token: "",
  };
  if (web) await request(session, "/api/login", "POST", { code });
  else {
    const v = await request<{ token: string }>(
      session,
      "/api/mobile/pair",
      "POST",
      { code },
    );
    session.token = v.token;
    await SecureStore.setItemAsync("tiho.session", JSON.stringify(session));
  }
  return session;
}
export async function forget(session: Session) {
  if (web) await request(session, "/api/logout", "POST", {});
  else await SecureStore.deleteItemAsync("tiho.session");
}
export async function upload(session: Session) {
  const result = await Picker.getDocumentAsync({
    type: "audio/*",
    copyToCacheDirectory: true,
    multiple: false,
  });
  if (result.canceled) return null;
  const file = result.assets[0];
  if (!file) return null;
  if (file.size !== undefined && (!file.size || file.size > 100 * 1024 * 1024))
    throw new Error("Принимаются непустые файлы до 100 МБ.");
  const head = {
    ...headers(session),
    "Content-Type": file.mimeType || "application/octet-stream",
    "X-Filename": encodeURIComponent(file.name),
  };
  let status: number, value: any;
  if (web) {
    if (!file.file) throw new Error("Не удалось прочитать файл.");
    const response = await fetch(session.server + "/api/recordings", {
      method: "POST",
      credentials: "include",
      headers: head,
      body: file.file,
    });
    status = response.status;
    value = await response.json();
  } else {
    const response = await FS.uploadAsync(
      session.server + "/api/recordings",
      file.uri,
      {
        httpMethod: "POST",
        uploadType: FS.FileSystemUploadType.BINARY_CONTENT,
        sessionType: FS.FileSystemSessionType.FOREGROUND,
        headers: head,
      },
    );
    status = response.status;
    value = JSON.parse(response.body);
  }
  if (status < 200 || status >= 300)
    throw new Error(
      value.error || "Загрузка не завершена. Проверь архив перед повтором.",
    );
  return value as { recording: Recording; duplicate: boolean };
}
export async function exportText(
  session: Session,
  id: string,
  section: string,
) {
  const response = await fetch(
    `${session.server}/api/recordings/${id}/export?section=${section}&format=txt`,
    { credentials: web ? "include" : "omit", headers: headers(session) },
  );
  if (!response.ok) throw new Error("Не удалось подготовить экспорт.");
  return response.text();
}
