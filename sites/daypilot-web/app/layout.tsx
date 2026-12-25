import type { Metadata } from 'next';
import './globals.css';
export const metadata: Metadata = { title: 'DayPilot — Your daily workspace', description: 'A voice-first workspace for planning your day.' };
export default function RootLayout({children}:{children:React.ReactNode}) {
  return <html lang="en"><body>{children}</body></html>;
}

