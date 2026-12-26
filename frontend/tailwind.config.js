/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Syne"', 'sans-serif'],
        body: ['"DM Sans"', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
      colors: {
        brand: {
          50:  '#eefbf3',
          100: '#d6f5e3',
          200: '#b0eacb',
          300: '#7dd8aa',
          400: '#48be84',
          500: '#25a266',
          600: '#178152',
          700: '#136644',
          800: '#125138',
          900: '#10422f',
        },
        surface: {
          DEFAULT: '#0d1117',
          2: '#161b22',
          3: '#21262d',
          4: '#30363d',
          5: '#3d444d',
        },
        ink: {
          DEFAULT: '#e6edf3',
          muted: '#7d8590',
          faint: '#3d444d',
        },
      },
      boxShadow: {
        'glow-green': '0 0 20px rgba(37,162,102,0.25)',
        'glow-sm': '0 0 8px rgba(37,162,102,0.15)',
      },
    },
  },
  plugins: [],
}
