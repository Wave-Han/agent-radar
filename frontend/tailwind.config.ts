import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // All colors/fonts come from tokens.css variables — no raw values.
      colors: {
        bg: "var(--bg)",
        surface: "var(--surface)",
        "surface-2": "var(--surface-2)",
        border: "var(--border)",
        text: "var(--text)",
        "text-dim": "var(--text-dim)",
        accent: "var(--accent)",
        down: "var(--down)",
        info: "var(--info)",
        warn: "var(--warn)",
      },
      fontFamily: {
        mono: "var(--mono)",
        sans: "var(--sans)",
      },
    },
  },
} satisfies Config;
