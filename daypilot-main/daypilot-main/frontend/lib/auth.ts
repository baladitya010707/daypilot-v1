import { createClient, type SupabaseClient } from '@supabase/supabase-js';

let client: SupabaseClient | undefined;
export function authClient() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  if (!url || !key) throw new Error('Set the Supabase URL and publishable key to connect your account.');
  client ??= createClient(url, key, { auth: { flowType: 'pkce' } });
  return client.auth;
}

export async function sessionToken() {
  const { data, error } = await authClient().getSession();
  if (error || !data.session) throw new Error('Your session expired. Sign in again.');
  return data.session.access_token;
}
