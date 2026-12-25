import Workspace from '../../components/workspace';
export function generateStaticParams() {
  const tabs = ['today', 'tasks', 'calendar', 'reminders', 'notifications', 'profile', 'settings'];
  return [
    ...tabs.flatMap(tab => [{ route: ['app', tab] }, { route: [tab] }]),
    { route: ['login'] }, { route: ['signup'] }, { route: ['auth', 'callback'] },
  ];
}
export default function Page(){ return <Workspace />; }

