/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./templates/**/*.html", "./apps/**/templates/**/*.html", "./static/js/**/*.js", "./apps/**/templatetags/*.py"],
  theme: {
    container: { center: true, padding: { DEFAULT: "1.25rem", xl: "0" } },
    extend: {
      screens: { xl: "1240px" },
      fontFamily: { sans: ["Montserrat", "system-ui", "sans-serif"] },
      colors: {
        brand: { DEFAULT: "#FF5D29", light: "#FE9C1C", muted: "#A3A3A3" },
        coffee: { 950: "#170A00", 900: "#1E0C00", 850: "#1F0700", 800: "#2A1206", 700: "#3A1D0E" },
      },
      backgroundImage: {
        "brand-grad": "linear-gradient(261.69deg, #FF5D29 12.12%, #FE9C1C 86.72%)",
      },
      boxShadow: {
        glow: "0 0 40px rgba(255, 93, 41, 0.45)",
        "glow-sm": "0 6px 24px rgba(255, 93, 41, 0.35)",
        card: "0 30px 60px -20px rgba(0, 0, 0, 0.6)",
      },
      keyframes: {
        float: { "0%,100%": { transform: "translateY(0) rotate(var(--r,0deg))" }, "50%": { transform: "translateY(-12px) rotate(var(--r,0deg))" } },
        wiggle: { "0%,100%": { transform: "rotate(var(--r,0deg))" }, "50%": { transform: "rotate(calc(var(--r,0deg) + 8deg))" } },
      },
      animation: {
        float: "float 4s ease-in-out infinite",
        "float-slow": "float 6s ease-in-out infinite",
        wiggle: "wiggle 5s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
