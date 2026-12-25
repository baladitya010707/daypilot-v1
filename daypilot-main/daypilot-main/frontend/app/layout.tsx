import type { Metadata } from 'next';
import './globals.css';
import './plan-motion.css';
import './scroll-story.css';
import './daylight.css';
import { AccountTransition } from '../components/account-transition';
export const metadata: Metadata = { title: 'DayPilot — Your daily workspace', description: 'A voice-first workspace for planning your day.' };
export default function RootLayout({children}:{children:React.ReactNode}) {
  return <html lang="en"><body><AccountTransition>{children}</AccountTransition></body></html>;
}

