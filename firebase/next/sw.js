/* Retires the old site's service worker (desk-v10). Browsers that installed the old desk
   fetch this file on their next visit: it clears the old caches and unregisters itself,
   so every visitor gets the new Nifty Desk straight from the network. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.map((k) => caches.delete(k)));
    await self.registration.unregister();
    const wins = await self.clients.matchAll({ type: 'window' });
    wins.forEach((w) => { try { w.navigate(w.url); } catch (e) {} });
  })());
});
