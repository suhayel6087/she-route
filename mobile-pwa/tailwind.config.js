/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          DEFAULT: '#0F172A',
          light:   '#1E293B',
          lighter: '#334155',
        },
        teal: {
          DEFAULT: '#0E7C86',
          light:   '#0EA5B0',
          dark:    '#0A5F68',
        },
        lavender: {
          DEFAULT: '#7C5CBF',
          light:   '#9B7DD4',
          dark:    '#5E3FA0',
        },
        cream:   '#F8FAFC',
        safe:    '#2E9E6B',
        caution: '#E8A317',
        risk:    '#D64550',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        card: '0 2px 12px rgba(14,124,134,0.08)',
        'card-hover': '0 4px 20px rgba(14,124,134,0.16)',
      },
    },
  },
  plugins: [],
}
