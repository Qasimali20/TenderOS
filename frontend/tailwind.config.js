/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: "#0f1b2d", soft: "#42526b", faint: "#6b7a90" },
        line: "#e3e8ef",
        canvas: "#f5f7fa",
        brand: { 50: "#eef4ff", 100: "#dbe7ff", 500: "#2456c8", 600: "#1c46a8", 700: "#173a8a", 900: "#0c1f4d" },
      },
      fontFamily: {
        display: ["Instrument Serif", "Georgia", "serif"],
        sans: ["Inter Variable", "Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      boxShadow: { card: "0 1px 2px rgba(15,27,45,.06), 0 1px 3px rgba(15,27,45,.04)" },
    },
  },
  plugins: [],
};
