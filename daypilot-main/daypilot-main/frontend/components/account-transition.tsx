'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { createContext, useContext, useEffect, useLayoutEffect, useRef } from 'react';

const Navigate = createContext<(href: string, link: HTMLAnchorElement) => void>(() => {});
const sweep = { duration: 620, easing: 'cubic-bezier(.65,0,.24,1)', fill: 'forwards' } as const;

export function AccountTransition({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const curtain = useRef<HTMLDivElement>(null);
  const destination = useRef('');
  const playback = useRef<Animation | null>(null);
  const recovery = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  function reset() {
    clearTimeout(recovery.current);
    destination.current = '';
    playback.current?.cancel();
    playback.current = null;
    if (curtain.current) curtain.current.hidden = true;
  }

  useEffect(() => {
    window.addEventListener('popstate', reset);
    window.addEventListener('pageshow', reset);
    return () => {
      window.removeEventListener('popstate', reset);
      window.removeEventListener('pageshow', reset);
      reset();
    };
  }, []);

  useLayoutEffect(() => {
    if (!destination.current || pathname !== destination.current || !curtain.current) return;
    playback.current?.cancel();
    playback.current = curtain.current.animate(
      [{ opacity: 1 }, { opacity: 0 }], { ...sweep, duration: 530 }
    );
    playback.current.finished.then(reset, () => {});
  }, [pathname]);

  function navigate(href: string, link: HTMLAnchorElement) {
    if (destination.current || pathname === href) return;
    const el = curtain.current;
    if (!el || !el.animate || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      router.push(href);
      return;
    }
    destination.current = href;
    const rect = link.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const radius = Math.ceil(Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))) + 4;
    el.hidden = false;
    playback.current = el.animate(
      [{ clipPath: `circle(0px at ${x}px ${y}px)` }, { clipPath: `circle(${radius}px at ${x}px ${y}px)` }], sweep
    );
    playback.current.finished.then(() => {
      if (destination.current !== href) return;
      recovery.current = setTimeout(reset, 4500);
      router.push(href, { scroll: true });
    }, () => {});
  }
  return <Navigate.Provider value={navigate}>{children}<div aria-hidden="true" ref={curtain} className="account-curtain" hidden/></Navigate.Provider>;
}

export function AccountLink({ href, children, className }: {
  href: '/login' | '/signup'; children: React.ReactNode; className?: string;
}) {
  const navigate = useContext(Navigate);
  const link = useRef<HTMLAnchorElement>(null);
  return <Link ref={link} href={href} className={className} onNavigate={event => {
    event.preventDefault();
    if (link.current) navigate(href, link.current);
  }}>{children}</Link>;
}
