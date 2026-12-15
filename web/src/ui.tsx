import { Moon, Sun } from 'lucide-react';
import { type ReactNode, useEffect, useState } from 'react';
import { type Lang, LANGS, STRINGS, useI18n } from './i18n';

// ---- Theme: light or dark like openvidu.io, following the system until chosen ----

export type Theme = 'light' | 'dark';
const THEME_KEY = 'jarvis.theme';

function initialTheme(): Theme {
  const saved = localStorage.getItem(THEME_KEY);
  if (saved === 'light' || saved === 'dark') return saved;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggle = () =>
    setTheme((t) => {
      const next = t === 'dark' ? 'light' : 'dark';
      localStorage.setItem(THEME_KEY, next);
      return next;
    });
  return [theme, toggle];
}

export function ThemeToggle({ theme, onToggle }: { theme: Theme; onToggle: () => void }) {
  const { t } = useI18n();
  return (
    <button className="icon-button" onClick={onToggle} title={theme === 'dark' ? t.lightTheme : t.darkTheme}>
      {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
    </button>
  );
}

export function LangSwitch({ lang, onChange }: { lang: Lang; onChange: (l: Lang) => void }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={STRINGS[lang].language}>
      {LANGS.map((l) => (
        <button
          key={l}
          role="radio"
          aria-checked={l === lang}
          className={l === lang ? 'active' : ''}
          onClick={() => onChange(l)}
        >
          {l === 'es' ? 'Español' : 'English'}
        </button>
      ))}
    </div>
  );
}

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-name">Jarvis</span>
      <span className="pill pill-platform">OpenVidu Platform</span>
    </div>
  );
}

/** A dark window, like the code window on openvidu.io: the same in both themes. */
export function Window({
  title,
  right,
  className = '',
  children,
}: {
  title: string;
  right?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={`window ${className}`}>
      <div className="window-bar">
        <span className="window-dots" aria-hidden>
          <i />
          <i />
          <i />
        </span>
        <span className="window-title">{title}</span>
        <span className="window-right">{right}</span>
      </div>
      <div className="window-body">{children}</div>
    </div>
  );
}
