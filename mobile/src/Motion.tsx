import React, { useEffect, useRef, useState } from "react";
import {
  Animated,
  AppState,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { AccessibilityInfo } from "react-native";
import Svg, {
  Circle,
  Defs,
  RadialGradient,
  Stop,
  ClipPath,
  G,
  Path,
} from "react-native-svg";
export function useReducedMotion() {
  const [reduced, set] = useState(false);
  useEffect(() => {
    AccessibilityInfo.isReduceMotionEnabled().then(set);
    const sub = AccessibilityInfo.addEventListener("reduceMotionChanged", set);
    return () => sub.remove();
  }, []);
  return reduced;
}
export function Orb({ size = 38 }: { size?: number }) {
  const t = useRef(new Animated.Value(0)).current,
    reduced = useReducedMotion();
  const [active, setActive] = useState(AppState.currentState === "active");
  useEffect(() => {
    const s = AppState.addEventListener("change", (x) =>
      setActive(x === "active"),
    );
    return () => s.remove();
  }, []);
  useEffect(() => {
    if (reduced || !active) return;
    const loop = Animated.loop(
      Animated.timing(t, {
        toValue: 1,
        duration: 6200,
        useNativeDriver: Platform.OS !== "web",
        isInteraction: false,
      }),
    );
    loop.start();
    return () => loop.stop();
  }, [reduced, active, t]);
  return (
    <Animated.View
      accessibilityLabel="Тихо"
      style={{
        width: size,
        height: size,
        borderRadius: size / 2,
        overflow: "hidden",
        transform: [
          {
            rotate: t.interpolate({
              inputRange: [0, 1],
              outputRange: ["0deg", "360deg"],
            }),
          },
          {
            scaleX: t.interpolate({
              inputRange: [0, 0.25, 0.5, 0.75, 1],
              outputRange: [1, 1.08, 0.94, 1.03, 1],
            }),
          },
        ],
      }}
    >
      <Svg width={size} height={size} viewBox="0 0 64 64">
        <Defs>
          <ClipPath id="orbClip">
            <Circle cx="32" cy="32" r="30" />
          </ClipPath>
          <RadialGradient id="a">
            <Stop offset="0" stopColor="#b28adf" />
            <Stop offset="1" stopColor="#b28adf" stopOpacity="0" />
          </RadialGradient>
          <RadialGradient id="b">
            <Stop offset="0" stopColor="#65d9c1" />
            <Stop offset="1" stopColor="#65d9c1" stopOpacity="0" />
          </RadialGradient>
          <RadialGradient id="c">
            <Stop offset="0" stopColor="#7ecce7" />
            <Stop offset="1" stopColor="#7ecce7" stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <G clipPath="url(#orbClip)">
          <Circle cx="32" cy="32" r="31" fill="#d5ebe7" />
          <Circle cx="15" cy="42" r="38" fill="url(#a)" />
          <Circle cx="48" cy="31" r="35" fill="url(#b)" />
          <Circle cx="27" cy="12" r="31" fill="url(#c)" />
          <Circle cx="23" cy="18" r="10" fill="white" opacity=".18" />
        </G>
      </Svg>
    </Animated.View>
  );
}
const icons: Record<string, string> = {
  all: "M4 5h16v14H4z M4 10h16",
  tasks: "M4 6l2 2 4-4 M13 6h7 M4 15l2 2 4-4 M13 15h7",
  ideas: "M9 18h6 M10 21h4 M8 14a6 6 0 1 1 8 0l-1 2H9z",
  favorite:
    "M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9z",
  trash: "M4 6h16 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7",
};
export function Icon({
  name,
  color = "#557269",
}: {
  name: string;
  color?: string;
}) {
  return (
    <Svg width={20} height={20} viewBox="0 0 24 24">
      <Path
        d={icons[name] || icons.all}
        fill="none"
        stroke={color}
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}
export function PillTabs({
  items,
  value,
  onChange,
}: {
  items: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  const [boxes, setBoxes] = useState<
    Record<string, { x: number; width: number }>
  >({});
  const x = useRef(new Animated.Value(0)).current,
    w = useRef(new Animated.Value(0)).current;
  const reduced = useReducedMotion();
  useEffect(() => {
    const b = boxes[value];
    if (!b) return;
    Animated.parallel([
      Animated.spring(x, {
        toValue: b.x,
        stiffness: 300,
        damping: 27,
        mass: 1,
        useNativeDriver: false,
      }),
      Animated.spring(w, {
        toValue: b.width,
        stiffness: 250,
        damping: 24,
        mass: 1,
        useNativeDriver: false,
      }),
    ]).start();
    if (reduced) {
      x.setValue(b.x);
      w.setValue(b.width);
    }
  }, [boxes, value, reduced, w, x]);
  return (
    <View style={m.tabs}>
      <Animated.View
        pointerEvents="none"
        style={[m.pill, { left: x, width: w }]}
      />
      {items.map((item) => (
        <Pressable
          key={item}
          accessibilityRole="tab"
          accessibilityState={{ selected: item === value }}
          onLayout={(e) => {
            const { x, width } = e.nativeEvent.layout;
            setBoxes((v) =>
              v[item]?.x === x && v[item]?.width === width
                ? v
                : { ...v, [item]: { x, width } },
            );
          }}
          onPress={() => onChange(item)}
          style={m.tab}
        >
          <Text
            style={{
              fontSize: 12,
              color: item === value ? "#294d42" : "#7a8a82",
            }}
          >
            {item}
          </Text>
        </Pressable>
      ))}
    </View>
  );
}
export function Wave({
  peaks = [],
  progress = 0,
}: {
  peaks: number[];
  progress?: number;
}) {
  const t = useRef(new Animated.Value(0)).current,
    reduced = useReducedMotion();
  useEffect(() => {
    if (reduced) return;
    const a = Animated.loop(
      Animated.sequence([
        Animated.timing(t, {
          toValue: 1,
          duration: 1300,
          useNativeDriver: Platform.OS !== "web",
          isInteraction: false,
        }),
        Animated.timing(t, {
          toValue: 0,
          duration: 1500,
          useNativeDriver: Platform.OS !== "web",
          isInteraction: false,
        }),
      ]),
    );
    a.start();
    return () => a.stop();
  }, [reduced, t]);
  return (
    <View accessibilityElementsHidden style={m.wave}>
      {Array.from({ length: 28 }, (_, i) => {
        const p = peaks[Math.floor((i * peaks.length) / 28)] || 0.06;
        return (
          <Animated.View
            key={i}
            style={{
              width: 3,
              borderRadius: 4,
              height: 4 + Math.sqrt(Math.max(0, Math.min(1, p))) * 30,
              backgroundColor: i / 28 < progress ? "#467f6c" : "#b8d5c9",
              transform: [
                {
                  scaleY: t.interpolate({
                    inputRange: [0, 1],
                    outputRange: i % 2 ? [0.75, 1.12] : [1.1, 0.8],
                  }),
                },
              ],
            }}
          />
        );
      })}
    </View>
  );
}
const m = StyleSheet.create({
  tabs: {
    flexDirection: "row",
    alignSelf: "flex-start",
    backgroundColor: "#e9eee8",
    borderRadius: 18,
    padding: 3,
    maxWidth: "100%",
  },
  tab: { paddingHorizontal: 12, paddingVertical: 9 },
  pill: {
    position: "absolute",
    top: 3,
    bottom: 3,
    borderRadius: 18,
    backgroundColor: "white",
  },
  wave: {
    height: 43,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 2,
    overflow: "hidden",
  },
});
