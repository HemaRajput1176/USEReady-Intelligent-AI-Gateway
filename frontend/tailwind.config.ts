import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        gateway: {
          bg: 'var(--color-bg-main)',
          card: 'var(--color-bg-card)',
          primary: 'var(--color-primary)',
          secondary: 'var(--color-secondary)',
          soft: 'var(--color-primary-soft)',
          text: 'var(--color-text-main)',
          muted: 'var(--color-text-secondary)',
          border: 'var(--color-border)',
          success: 'var(--color-success)',
          warning: 'var(--color-warning)',
          error: 'var(--color-error)',
        },
      },
      fontFamily: {
        sans: [
          'Inter',
          '-apple-system',
          'BlinkMacSystemFont',
          'Segoe UI',
          'Roboto',
          'sans-serif',
        ],
      },
      boxShadow: {
        card: '0 1px 2px 0 rgba(38, 51, 45, 0.04), 0 1px 3px 0 rgba(38, 51, 45, 0.03)',
        'card-hover':
          '0 4px 12px -2px rgba(38, 51, 45, 0.06), 0 2px 4px -1px rgba(38, 51, 45, 0.03)',
        popover: '0 10px 25px -5px rgba(38, 51, 45, 0.08), 0 4px 10px -2px rgba(38, 51, 45, 0.04)',
      },
      borderRadius: {
        card: '12px',
        control: '8px',
      },
    },
  },
  plugins: [],
};

export default config;
