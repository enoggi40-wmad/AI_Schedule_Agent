import App from '@/components/App';
import { Gate } from '@/components/Gate';
import { headers } from 'next/headers';
import { ask, publicHost, token } from '@/lib/server';

export default async function Page() {
  const device = await token();
  const known = device ? (await ask('/me', { headers: { Authorization: `Bearer ${device}` } })).status : 401;
  if (known !== 401) return <App />;
  // Kakao sends people back to the address from outside only, so the button is of no use on another one.
  const outside = publicHost() !== '' && (await headers()).get('host')?.toLowerCase() === publicHost();
  const ready = outside ? await ask('/kakao/ready') : null;
  return <Gate kakao={ready?.ok ? (await ready.json()).on : false} />;
}
