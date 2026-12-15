/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Redesigned SaaS palette (slate neutrals + indigo accent). Token
        // names are unchanged so existing components restyle consistently:
        // paper = page background, ink = primary text, muted = secondary
        // text, line = borders, accent = indigo-600 primary, ok = emerald.
        paper: '#f8fafc',
        ink: '#0f172a',
        muted: '#64748b',
        line: '#e2e8f0',
        accent: '#4f46e5',
        accenthover: '#4338ca',
        ok: '#059669',
      },
      fontFamily: {
        sans: [
          'Inter',
          'system-ui',
          '-apple-system',
          '"Segoe UI"',
          'Roboto',
          'Helvetica Neue',
          'Arial',
          'sans-serif',
        ],
      },
      boxShadow: {
        card: '0 1px 2px rgb(15 23 42 / 0.04), 0 8px 24px -12px rgb(15 23 42 / 0.08)',
        lift: '0 4px 8px rgb(15 23 42 / 0.06), 0 16px 32px -16px rgb(15 23 42 / 0.16)',
      },
    },
  },
  plugins: [],
};
