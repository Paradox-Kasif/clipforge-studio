/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        obsidian: {
          950: "#070a0f",
          900: "#090c12",
          850: "#101520",
          800: "#161d2c",
          700: "#222c40",
        },
        crimson: {
          400: "#ff6b78",
          500: "#d62839",
          600: "#be1e2d",
        },
      },
      fontFamily: {
        sans: ["'IBM Plex Sans'", "system-ui", "sans-serif"],
        mono: ["'JetBrains Mono'", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};
