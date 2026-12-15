import colors from "tailwindcss/colors";

// Deprecated aliases (reading them logs a warning) plus the scales we replace.
const SKIP = new Set([
  "lightBlue",
  "warmGray",
  "trueGray",
  "coolGray",
  "blueGray",
  "violet",
  "cyan",
]);

/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    // Replace (not extend) the default violet/cyan scales so off-palette shades cannot be used.
    colors: {
      ...Object.fromEntries(
        Object.keys(colors)
          .filter((k) => !SKIP.has(k))
          .map((k) => [k, colors[k]]),
      ),
      violet: {
        DEFAULT: "#7c5cff",
        300: "#a48bff",
        600: "#6d4aff",
        700: "#5f3ef5",
      },
      cyan: { DEFAULT: "#22d3ee" },
    },
    extend: {
      colors: {
        ink: {
          900: "#0c0e14",
          800: "#151925",
          700: "#1b2030",
          600: "#222838",
          400: "#5d6578",
          300: "#8b93a7",
          100: "#d8dce8",
        },
        ok: "#4ade80",
        warn: "#fbbf24",
        bad: "#f87171",
      },
      fontFamily: {
        display: [
          '"Space Grotesk"',
          "ui-sans-serif",
          "system-ui",
          "sans-serif",
        ],
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: [
          '"JetBrains Mono"',
          "ui-monospace",
          "SFMono-Regular",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};
