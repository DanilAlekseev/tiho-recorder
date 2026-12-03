import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  AppState,
  Modal,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import { useAudioPlayer, useAudioPlayerStatus } from "expo-audio";
import * as Clipboard from "expo-clipboard";
import * as Sharing from "expo-sharing";
import { File, Paths } from "expo-file-system";
import {
  Session,
  Recording,
  Task,
  request,
  loadSession,
  pair,
  forget,
  upload,
  exportText,
  headers,
  web,
  browserServer,
} from "./src/api";
import { Orb, Icon, Wave, PillTabs, useReducedMotion } from "./src/Motion";
const nav = [
  ["all", "Все записи"],
  ["tasks", "Задачи"],
  ["ideas", "Идеи"],
  ["favorite", "Избранное"],
  ["trash", "Корзина"],
] as const;
const categories = ["Все", "Мысли", "Работа", "Личное", "Встречи"],
  sections = ["Итог", "Текст", "Идеи", "Задачи"],
  keys = ["summary", "transcript", "ideas", "tasks"];
const statuses: Record<string, string> = {
  ready: "Готово",
  queued: "В очереди",
  transcribing: "Распознаём",
  awaiting_analysis: "Собираем мысли",
  analyzing: "Собираем мысли",
  error: "Нужен повтор",
  cancelled: "Остановлено",
};
const minute = (v = 0) =>
  `${Math.floor(v / 60)}:${String(Math.floor(v % 60)).padStart(2, "0")}`;
function Button({
  label,
  onPress,
  subtle = false,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  subtle?: boolean;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        s.button,
        subtle && s.subtle,
        disabled && { opacity: 0.45 },
        pressed && { transform: [{ scale: 0.96 }] },
      ]}
    >
      <Text style={subtle ? s.subtleText : s.buttonText}>{label}</Text>
    </Pressable>
  );
}
function Audio({ session, row }: { session: Session; row: Recording }) {
  const player = useAudioPlayer(
      {
        uri: session.server + `/api/recordings/${row.id}/audio`,
        headers: headers(session),
      },
      { updateInterval: 150 },
    ),
    state = useAudioPlayerStatus(player);
  return (
    <View style={s.audio}>
      <Wave
        peaks={row.peaks}
        progress={state.duration ? state.currentTime / state.duration : 0}
      />
      <View style={s.row}>
        <Button
          label={state.playing ? "Пауза" : "Слушать"}
          disabled={!state.isLoaded}
          onPress={() => (state.playing ? player.pause() : player.play())}
        />
        <Text style={s.meta}>
          {minute(state.currentTime)} / {minute(state.duration)}
        </Text>
      </View>
      <View style={s.row}>
        <Button
          subtle
          label="−15 сек"
          onPress={() =>
            void player.seekTo(Math.max(0, state.currentTime - 15))
          }
        />
        <Button
          subtle
          label="+15 сек"
          onPress={() =>
            void player.seekTo(Math.min(state.duration, state.currentTime + 15))
          }
        />
      </View>
    </View>
  );
}
function Tiho() {
  const { width } = useWindowDimensions(),
    small = width < 700,
    reduced = useReducedMotion();
  const [session, setSession] = useState<Session | null>(null),
    [boot, setBoot] = useState(true),
    [server, setServer] = useState(browserServer()),
    [code, setCode] = useState("");
  const [rows, setRows] = useState<Recording[]>([]),
    [view, setView] = useState("all"),
    [category, setCategory] = useState("Все"),
    [query, setQuery] = useState("");
  const [detail, setDetail] = useState<Recording | null>(null),
    [tab, setTab] = useState("Итог"),
    [collapsed, setCollapsed] = useState(small),
    [loading, setLoading] = useState(false),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const [editor, setEditor] = useState(false),
    [title, setTitle] = useState(""),
    [editCategory, setEditCategory] = useState("Мысли");
  const [editTask, setEditTask] = useState<{
      row: Recording;
      task: Task;
    } | null>(null),
    [taskText, setTaskText] = useState(""),
    [taskDue, setTaskDue] = useState("");
  const [pairing, setPairing] = useState<{
    code: string;
    lan_urls: string[];
  } | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const requestVersion = useRef(0);
  useEffect(() => {
    const timer = setTimeout(() => setSearchTerm(query), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const sidebarWidth = useRef(new Animated.Value(small ? 62 : 184)).current,
    selectorY = useRef(new Animated.Value(56)).current;
  const refresh = useCallback(
    async (current = session, quiet = false) => {
      if (!current) return;
      const version = ++requestVersion.current;
      if (!quiet) setLoading(true);
      try {
        const result = await request<{ recordings: Recording[] }>(
          current,
          "/api/recordings?trash=" +
            (view === "trash" ? "1" : "0") +
            "&q=" +
            encodeURIComponent(searchTerm),
        );
        if (version !== requestVersion.current) return;
        setRows(result.recordings);
        if (detail && view !== "trash") {
          try {
            const updated = await request<Recording>(
              current,
              `/api/recordings/${detail.id}`,
            );
            if (version === requestVersion.current) setDetail(updated);
          } catch {
            if (version === requestVersion.current) setDetail(null);
          }
        }
      } catch (e) {
        if (!quiet) setMessage((e as Error).message);
      } finally {
        if (!quiet && version === requestVersion.current) setLoading(false);
      }
    },
    [session, view, detail?.id, searchTerm],
  );
  useEffect(() => {
    loadSession()
      .then(async (value) => {
        if (value) {
          try {
            await request(value, "/api/recordings");
            setSession(value);
          } catch {}
        }
      })
      .catch(() =>
        setMessage("Не удалось восстановить подключение. Введи новый код."),
      )
      .finally(() => setBoot(false));
  }, []);
  useEffect(() => {
    void refresh();
    const interval = setInterval(() => {
      if (AppState.currentState === "active") void refresh(session, true);
    }, 5000);
    const sub = AppState.addEventListener("change", (x) => {
      if (x === "active") void refresh(session, true);
    });
    return () => {
      clearInterval(interval);
      sub.remove();
    };
  }, [refresh, session]);
  useEffect(() => {
    const to = collapsed ? 62 : small ? 154 : 184;
    if (reduced) {
      sidebarWidth.setValue(to);
      return;
    }
    Animated.spring(sidebarWidth, {
      toValue: to,
      stiffness: 260,
      damping: 27,
      mass: 1,
      useNativeDriver: false,
    }).start();
  }, [collapsed, small, reduced, sidebarWidth]);
  useEffect(() => {
    const to = 56 + nav.findIndex(([id]) => id === view) * 50;
    if (reduced) {
      selectorY.setValue(to);
      return;
    }
    Animated.spring(selectorY, {
      toValue: to,
      stiffness: 300,
      damping: 26,
      mass: 1,
      useNativeDriver: false,
    }).start();
  }, [view, reduced, selectorY]);
  useEffect(() => {
    if (!message) return;
    const t = setTimeout(() => setMessage(""), 6500);
    return () => clearTimeout(t);
  }, [message]);
  async function act(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await work();
    } catch (e) {
      setMessage((e as Error).message || "Проверь подключение.");
    } finally {
      setBusy(false);
    }
  }
  async function open(row: Recording) {
    if (!session) return;
    await act(async () => {
      setDetail(await request(session, `/api/recordings/${row.id}`));
      setTab("Итог");
    });
  }
  async function patch(row: Recording, body: unknown) {
    if (!session) return;
    const updated = await request<Recording>(
      session,
      `/api/recordings/${row.id}`,
      "PATCH",
      body,
    );
    setRows((v) => v.map((r) => (r.id === updated.id ? updated : r)));
    if (detail?.id === row.id) setDetail(updated);
  }
  async function rowAction(row: Recording, action: string) {
    if (!session) return;
    await request(session, `/api/recordings/${row.id}/${action}`, "POST", {});
    setDetail(null);
    await refresh();
    setMessage(
      action === "trash"
        ? "В корзине. Запись можно восстановить."
        : action === "restore"
          ? "Запись восстановлена."
          : "Готово",
    );
  }
  async function taskAction(row: Recording, task: Task, changes: object) {
    if (!session) return;
    const updated = await request<Recording>(
      session,
      `/api/recordings/${row.id}/tasks`,
      "POST",
      { id: task.id, ...changes },
    );
    setRows((v) => v.map((r) => (r.id === updated.id ? updated : r)));
    if (detail?.id === row.id) setDetail(updated);
  }
  async function exportSection(copy = false) {
    if (!session || !detail) return;
    const key = keys[sections.indexOf(tab)] || "summary",
      text = await exportText(session, detail.id, key);
    if (copy) {
      await Clipboard.setStringAsync(text);
      setMessage("Скопировано");
      return;
    }
    const filename = `tiho-${detail.id.slice(0, 8)}-${key}.txt`;
    if (web) {
      const url = URL.createObjectURL(
          new Blob([text], { type: "text/plain;charset=utf-8" }),
        ),
        a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } else {
      const file = new File(Paths.cache, filename);
      try {
        file.write(text);
        if (!(await Sharing.isAvailableAsync()))
          throw new Error("Экспорт недоступен. Используй копирование.");
        await Sharing.shareAsync(file.uri, {
          mimeType: "text/plain",
          UTI: "public.plain-text",
        });
      } finally {
        if (file.exists) file.delete();
      }
    }
    setMessage("Экспорт подготовлен");
  }
  function tasks(row: Recording) {
    return row.analysis?.tasks.map((task) => (
      <View key={task.id} style={s.task}>
        <Text style={s.body}>{task.text}</Text>
        {!!task.due_hint && <Text style={s.meta}>{task.due_hint}</Text>}
        <Text style={s.evidence}>{task.evidence}</Text>
        <View style={s.row}>
          <Button
            disabled={busy}
            subtle={task.confirmed}
            label={task.confirmed ? "✓ Принято" : "Принять"}
            onPress={() =>
              void act(async () => {
                await taskAction(row, task, { confirmed: !task.confirmed });
                setMessage(
                  task.confirmed
                    ? "Подтверждение снято"
                    : "Предложение принято",
                );
              })
            }
          />
          <Button
            subtle
            label="Изменить"
            onPress={() => {
              setTaskText(task.text);
              setTaskDue(task.due_hint || "");
              setEditTask({ row, task });
            }}
          />
          {!detail && (
            <Button subtle label="К записи" onPress={() => void open(row)} />
          )}
        </View>
      </View>
    ));
  }
  if (boot)
    return (
      <SafeAreaView style={s.loading}>
        <Orb size={54} />
        <ActivityIndicator color="#608c78" />
      </SafeAreaView>
    );
  if (!session)
    return (
      <SafeAreaView style={s.root}>
        <ScrollView contentContainerStyle={s.login}>
          <Orb size={66} />
          <Text style={s.logo}>тихо</Text>
          <Text style={s.heading}>Твои мысли рядом.</Text>
          <Text style={s.meta}>
            Телефон и компьютер должны быть в одной Wi-Fi сети. На компьютере
            открой сайт → «Подключить телефон».
          </Text>
          {!web && (
            <TextInput
              accessibilityLabel="Адрес сервера"
              style={s.input}
              value={server}
              onChangeText={setServer}
              placeholder="http://192.168.1.100:8767"
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="url"
            />
          )}
          <TextInput
            accessibilityLabel="Код подключения"
            style={s.input}
            value={code}
            onChangeText={setCode}
            placeholder="Восьмизначный код"
            keyboardType="number-pad"
            maxLength={9}
          />
          <Button
            disabled={busy || code.replace(/ /g, "").length !== 8}
            label={busy ? "Подключаем…" : "Подключиться"}
            onPress={() =>
              void act(async () => {
                setSession(await pair(server, code));
                setCode("");
              })
            }
          />
          {!!message && (
            <Text accessibilityRole="alert" style={s.error}>
              {message}
            </Text>
          )}
        </ScrollView>
      </SafeAreaView>
    );
  const filtered = rows.filter(
    (r) =>
      (view !== "favorite" || r.favorite) &&
      (category === "Все" || r.category === category) &&
      (view !== "tasks" || !!r.analysis?.tasks.length) &&
      (view !== "ideas" || !!r.analysis?.ideas.length),
  );
  return (
    <SafeAreaView style={s.root}>
      <StatusBar style="dark" />
      <View style={s.header}>
        <View style={s.row}>
          <Orb />
          <Text style={s.logo}>тихо</Text>
        </View>
        <Button
          subtle
          label="Выйти"
          onPress={() =>
            void act(async () => {
              await forget(session);
              setSession(null);
              setRows([]);
              setDetail(null);
            })
          }
        />
      </View>
      <View style={s.workspace}>
        <Animated.View style={[s.sidebar, { width: sidebarWidth }]}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={
              collapsed
                ? "Развернуть боковую панель"
                : "Свернуть боковую панель"
            }
            onPress={() => setCollapsed((v) => !v)}
            style={s.collapse}
          >
            <Text style={s.collapseText}>{collapsed ? "›" : "‹"}</Text>
          </Pressable>
          <Animated.View
            pointerEvents="none"
            style={[s.navPill, { top: selectorY }]}
          />
          {nav.map(([id, label]) => (
            <Pressable
              key={id}
              accessibilityRole="button"
              accessibilityLabel={label}
              accessibilityState={{ selected: view === id }}
              onPress={() => {
                setView(id);
                setDetail(null);
              }}
              style={s.navItem}
            >
              <Icon name={id} color={view === id ? "#315d4c" : "#89958c"} />
              {!collapsed && (
                <Text numberOfLines={1} style={s.navLabel}>
                  {label}
                </Text>
              )}
            </Pressable>
          ))}
        </Animated.View>
        <ScrollView
          style={s.content}
          contentContainerStyle={{ paddingBottom: 30 }}
          refreshControl={
            <RefreshControl
              refreshing={loading}
              onRefresh={() => void refresh()}
              tintColor="#608c78"
            />
          }
          keyboardShouldPersistTaps="handled"
        >
          {detail ? (
            <View>
              <Button
                subtle
                label="‹ Все записи"
                onPress={() => setDetail(null)}
              />
              <View style={s.reader}>
                <Text style={s.category}>{detail.category}</Text>
                <Text style={[s.heading, small && { fontSize: 24 }]}>
                  {detail.title}
                </Text>
                <View style={s.row}>
                  <Button
                    subtle
                    disabled={busy}
                    label={detail.favorite ? "★ Сохранено" : "☆ Сохранить"}
                    onPress={() =>
                      void act(() =>
                        patch(detail, { favorite: !detail.favorite }),
                      )
                    }
                  />
                  <Button
                    subtle
                    label="Изменить"
                    onPress={() => {
                      setTitle(detail.title);
                      setEditCategory(detail.category);
                      setEditor(true);
                    }}
                  />
                </View>
                {detail.status === "ready" ? (
                  <Audio key={detail.id} session={session} row={detail} />
                ) : (
                  <Text style={s.meta}>
                    {statuses[detail.status] || detail.status}
                  </Text>
                )}
                <ScrollView horizontal showsHorizontalScrollIndicator={false}>
                  <PillTabs items={sections} value={tab} onChange={setTab} />
                </ScrollView>
                <View style={s.section}>
                  {tab === "Итог" && (
                    <>
                      <Text selectable style={s.body}>
                        {detail.analysis?.summary ||
                          "Итог появится после обработки."}
                      </Text>
                      {detail.analysis?.key_points.map((p, i) => (
                        <Text selectable key={i} style={s.point}>
                          · {p}
                        </Text>
                      ))}
                      {!!detail.analysis?.uncertainties.length && (
                        <Text style={s.meta}>
                          {detail.analysis.uncertainties.join("\n")}
                        </Text>
                      )}
                    </>
                  )}
                  {tab === "Текст" && (
                    <Text selectable style={s.body}>
                      {detail.transcript ||
                        "Текст появится после распознавания."}
                    </Text>
                  )}
                  {tab === "Идеи" &&
                    (detail.analysis?.ideas.length ? (
                      detail.analysis.ideas.map((p, i) => (
                        <Text selectable key={i} style={s.point}>
                          · {p}
                        </Text>
                      ))
                    ) : (
                      <Text style={s.meta}>Отдельных идей пока нет.</Text>
                    ))}
                  {tab === "Задачи" &&
                    (detail.analysis?.tasks.length ? (
                      tasks(detail)
                    ) : (
                      <Text style={s.meta}>Предложений задач пока нет.</Text>
                    ))}
                </View>
                <View style={s.row}>
                  <Button
                    subtle
                    label="Копировать"
                    disabled={busy}
                    onPress={() => void act(() => exportSection(true))}
                  />
                  <Button
                    label="Экспорт"
                    disabled={busy}
                    onPress={() => void act(() => exportSection())}
                  />
                </View>
                {detail.error && (
                  <Text style={s.error}>
                    Обработка прервалась. Можно повторить.
                  </Text>
                )}
                <View style={[s.row, { marginTop: 24 }]}>
                  {["error", "cancelled"].includes(detail.status) && (
                    <Button
                      subtle
                      label="Повторить"
                      disabled={busy}
                      onPress={() => void act(() => rowAction(detail, "retry"))}
                    />
                  )}
                  <Button
                    subtle
                    label="В корзину"
                    disabled={busy}
                    onPress={() => void act(() => rowAction(detail, "trash"))}
                  />
                </View>
              </View>
            </View>
          ) : (
            <View>
              <View style={s.titleRow}>
                <Text style={[s.heading, small && { fontSize: 25 }]}>
                  {nav.find(([id]) => id === view)?.[1]}
                </Text>
                {view !== "trash" && (
                  <Button
                    label={busy ? "Подожди…" : "+ Аудио"}
                    disabled={busy}
                    onPress={() =>
                      void act(async () => {
                        const result = await upload(session);
                        if (result) {
                          await refresh();
                          setMessage(
                            result.duplicate
                              ? "Запись уже есть в архиве."
                              : "Сохранено. Обработка продолжится в фоне.",
                          );
                        }
                      })
                    }
                  />
                )}
              </View>
              <TextInput
                accessibilityLabel="Поиск в архиве"
                placeholder="Найти мысль или запись"
                style={s.input}
                value={query}
                onChangeText={setQuery}
              />
              <ScrollView
                horizontal
                showsHorizontalScrollIndicator={false}
                style={{ marginBottom: 18 }}
              >
                <PillTabs
                  items={categories}
                  value={category}
                  onChange={setCategory}
                />
              </ScrollView>
              {!filtered.length && !loading && (
                <View style={s.empty}>
                  <Text style={s.body}>Здесь пока тихо.</Text>
                  <Text style={s.meta}>
                    Добавь аудио или выбери другую категорию.
                  </Text>
                </View>
              )}
              {filtered.map(
                (row) =>
                  (view === "tasks"
                    ? !!row.analysis?.tasks.length
                    : view === "ideas"
                      ? !!row.analysis?.ideas.length
                      : true) && (
                    <View key={row.id} style={s.card}>
                      <View style={s.cardTop}>
                        <Text style={s.category}>{row.category}</Text>
                        <Pressable
                          accessibilityRole="button"
                          accessibilityLabel={
                            row.favorite
                              ? "Убрать из избранного"
                              : "В избранное"
                          }
                          disabled={busy}
                          onPress={() =>
                            void act(() =>
                              patch(row, { favorite: !row.favorite }),
                            )
                          }
                        >
                          <Text style={s.star}>{row.favorite ? "★" : "☆"}</Text>
                        </Pressable>
                      </View>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={"Открыть " + row.title}
                        onPress={() => view !== "trash" && void open(row)}
                      >
                        <Text style={s.cardTitle}>{row.title}</Text>
                      </Pressable>
                      {view === "trash" ? (
                        <Button
                          label="Восстановить"
                          disabled={busy}
                          onPress={() =>
                            void act(() => rowAction(row, "restore"))
                          }
                        />
                      ) : view === "tasks" ? (
                        tasks(row)
                      ) : view === "ideas" ? (
                        row.analysis?.ideas.map((idea, i) => (
                          <Text key={i} selectable style={s.point}>
                            · {idea}
                          </Text>
                        ))
                      ) : (
                        <Pressable onPress={() => void open(row)}>
                          <Text numberOfLines={2} style={s.preview}>
                            {row.analysis?.summary ||
                              statuses[row.status] ||
                              "Обрабатываем"}
                          </Text>
                          <Wave peaks={row.peaks} />
                        </Pressable>
                      )}
                      <View style={s.cardFoot}>
                        <Text style={s.meta}>
                          {new Date(row.created_at).toLocaleDateString(
                            "ru-RU",
                            { day: "numeric", month: "short" },
                          )}
                          {row.duration ? " · " + minute(row.duration) : ""}
                        </Text>
                        <Text style={s.meta}>
                          {statuses[row.status] || row.status}
                        </Text>
                      </View>
                    </View>
                  ),
              )}
              {web && (
                <Button
                  subtle
                  label="Подключить телефон"
                  onPress={() =>
                    void act(async () => {
                      const p = await request<{ code: string }>(
                          session,
                          "/api/pairing",
                        ),
                        sys = await request<{ lan_urls: string[] }>(
                          session,
                          "/api/system",
                        );
                      setPairing({ ...p, lan_urls: sys.lan_urls });
                    })
                  }
                />
              )}
            </View>
          )}
        </ScrollView>
      </View>
      {!!message && (
        <Pressable
          accessibilityRole="alert"
          style={s.toast}
          onPress={() => setMessage("")}
        >
          <Text style={s.toastText}>{message}</Text>
        </Pressable>
      )}
      <Modal
        visible={editor || !!editTask || !!pairing}
        transparent
        animationType={reduced ? "none" : "fade"}
        onRequestClose={() => {
          setEditor(false);
          setEditTask(null);
          setPairing(null);
        }}
      >
        <View style={s.backdrop}>
          <ScrollView
            contentContainerStyle={s.modalScroll}
            keyboardShouldPersistTaps="handled"
          >
            <View style={s.modal}>
              {pairing ? (
                <>
                  <Text style={s.heading}>Подключить телефон</Text>
                  <Text selectable style={s.pairCode}>
                    {pairing.code.slice(0, 4) + " " + pairing.code.slice(4)}
                  </Text>
                  {pairing.lan_urls.map((url) => (
                    <Text selectable style={s.body} key={url}>
                      {url}
                    </Text>
                  ))}
                  <Text style={s.meta}>
                    Код одноразовый, действует 10 минут. Укажи адрес в
                    приложении и введи код.
                  </Text>
                </>
              ) : editTask ? (
                <>
                  <Text style={s.heading}>Предложение задачи</Text>
                  <TextInput
                    accessibilityLabel="Текст задачи"
                    multiline
                    style={s.input}
                    value={taskText}
                    onChangeText={setTaskText}
                  />
                  <Text style={s.meta}>{[...taskText].length} / 4000</Text>
                  <TextInput
                    accessibilityLabel="Срок задачи"
                    style={s.input}
                    value={taskDue}
                    onChangeText={setTaskDue}
                    placeholder="Срок, если нужен"
                  />
                  <Text style={s.meta}>{[...taskDue].length} / 4000</Text>
                  <Text style={s.evidence}>{editTask.task.evidence}</Text>
                  <Button
                    label="Сохранить"
                    disabled={
                      busy ||
                      !taskText.trim() ||
                      [...taskText].length > 4000 ||
                      [...taskDue].length > 4000
                    }
                    onPress={() =>
                      void act(async () => {
                        await taskAction(editTask.row, editTask.task, {
                          text: taskText,
                          due_hint: taskDue,
                        });
                        setEditTask(null);
                        setMessage("Сохранено");
                      })
                    }
                  />
                </>
              ) : (
                <>
                  <Text style={s.heading}>Изменить запись</Text>
                  <TextInput
                    accessibilityLabel="Название записи"
                    style={s.input}
                    value={title}
                    onChangeText={setTitle}
                  />
                  <Text style={s.meta}>{[...title].length} / 180</Text>
                  <View style={s.row}>
                    {categories.slice(1).map((c) => (
                      <Button
                        key={c}
                        subtle={editCategory !== c}
                        label={c}
                        onPress={() => setEditCategory(c)}
                      />
                    ))}
                  </View>
                  <Button
                    label="Сохранить"
                    disabled={busy || !title.trim() || [...title].length > 180}
                    onPress={() =>
                      void act(async () => {
                        if (detail)
                          await patch(detail, {
                            title,
                            category: editCategory,
                          });
                        setEditor(false);
                        setMessage("Сохранено");
                      })
                    }
                  />
                </>
              )}
              <Button
                subtle
                label="Закрыть"
                disabled={busy}
                onPress={() => {
                  setEditor(false);
                  setEditTask(null);
                  setPairing(null);
                }}
              />
            </View>
          </ScrollView>
        </View>
      </Modal>
    </SafeAreaView>
  );
}
export default function App() {
  return (
    <SafeAreaProvider>
      <Tiho />
    </SafeAreaProvider>
  );
}
const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#f6f7f1" },
  loading: {
    flex: 1,
    backgroundColor: "#f6f7f1",
    alignItems: "center",
    justifyContent: "center",
    gap: 20,
  },
  header: {
    paddingHorizontal: 20,
    paddingVertical: 13,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  logo: {
    fontSize: 29,
    fontWeight: "600",
    color: "#365a4b",
    letterSpacing: -1,
  },
  workspace: { flex: 1, flexDirection: "row", gap: 10, paddingHorizontal: 8 },
  sidebar: {
    alignSelf: "flex-start",
    backgroundColor: "#edf0e9",
    borderRadius: 24,
    overflow: "hidden",
    paddingTop: 56,
    paddingBottom: 10,
  },
  collapse: {
    position: "absolute",
    top: 6,
    right: 8,
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  collapseText: { fontSize: 29, color: "#6e8376" },
  navPill: {
    position: "absolute",
    left: 6,
    right: 6,
    height: 44,
    borderRadius: 18,
    backgroundColor: "white",
  },
  navItem: {
    height: 50,
    paddingHorizontal: 21,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  navLabel: { fontSize: 12, color: "#496453", flexShrink: 1 },
  content: { flex: 1, minWidth: 0, paddingHorizontal: 3 },
  heading: {
    fontSize: 30,
    fontWeight: "500",
    letterSpacing: -0.8,
    color: "#334e40",
    marginBottom: 15,
    flexShrink: 1,
  },
  titleRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    marginTop: 12,
    marginBottom: 13,
  },
  row: { flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 9 },
  button: {
    backgroundColor: "#537d68",
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
    minHeight: 44,
  },
  buttonText: { color: "#fff", fontSize: 13, fontWeight: "500" },
  subtle: { backgroundColor: "#eaf0e8" },
  subtleText: { color: "#55705e", fontSize: 12 },
  input: {
    backgroundColor: "#fff",
    borderRadius: 17,
    padding: 14,
    minHeight: 48,
    color: "#344f41",
    fontSize: 14,
    marginBottom: 12,
  },
  card: {
    backgroundColor: "#fff",
    borderRadius: 24,
    padding: 17,
    marginBottom: 12,
  },
  cardTop: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 5,
  },
  category: {
    color: "#6f8b76",
    fontSize: 11,
    fontWeight: "500",
    backgroundColor: "#eff4ed",
    paddingVertical: 6,
    paddingHorizontal: 10,
    borderRadius: 12,
    alignSelf: "flex-start",
  },
  star: { fontSize: 25, color: "#8aa08e", padding: 6 },
  cardTitle: {
    fontSize: 20,
    fontWeight: "500",
    lineHeight: 26,
    color: "#334e40",
    marginVertical: 10,
  },
  preview: { fontSize: 13, color: "#7d8b7f", lineHeight: 20, marginBottom: 10 },
  cardFoot: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    gap: 5,
    marginTop: 12,
  },
  meta: { color: "#89958a", fontSize: 12, lineHeight: 19 },
  body: { fontSize: 15, lineHeight: 25, color: "#425b4b" },
  point: { fontSize: 14, lineHeight: 24, color: "#536b58", marginVertical: 6 },
  reader: {
    backgroundColor: "#fff",
    borderRadius: 24,
    padding: 17,
    marginTop: 14,
  },
  section: { paddingVertical: 20 },
  audio: {
    backgroundColor: "#f5f7f1",
    borderRadius: 19,
    padding: 12,
    marginVertical: 18,
    gap: 12,
  },
  task: {
    backgroundColor: "#f6f8f2",
    borderRadius: 18,
    padding: 13,
    gap: 9,
    marginVertical: 7,
  },
  evidence: { fontSize: 12, color: "#9ca69b", lineHeight: 19 },
  empty: { padding: 22, gap: 10 },
  toast: {
    position: "absolute",
    bottom: 25,
    left: 24,
    right: 24,
    backgroundColor: "#3e5e4d",
    borderRadius: 20,
    padding: 16,
  },
  toastText: { color: "#fff", fontSize: 13, lineHeight: 20 },
  error: { color: "#a25244", fontSize: 13, lineHeight: 21, marginVertical: 12 },
  login: {
    flexGrow: 1,
    justifyContent: "center",
    alignSelf: "center",
    width: "100%",
    maxWidth: 480,
    padding: 30,
    gap: 14,
  },
  backdrop: { flex: 1, backgroundColor: "rgba(30,48,36,.2)" },
  modalScroll: { flexGrow: 1, justifyContent: "center", padding: 22 },
  modal: {
    alignSelf: "center",
    width: "100%",
    maxWidth: 480,
    backgroundColor: "#f8faf5",
    padding: 23,
    borderRadius: 28,
    gap: 12,
  },
  pairCode: {
    fontSize: 36,
    color: "#557d68",
    letterSpacing: 4,
    textAlign: "center",
  },
});
