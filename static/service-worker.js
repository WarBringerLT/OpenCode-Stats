/* Pass-through service worker for OpenCode Stats.

   It controls the app's root scope so the manifest start_url (/) is within
   the worker scope. Every request is forwarded to the network untouched and
   nothing is ever cached, so private statistics are never stored for offline
   use. */
"use strict";

self.addEventListener("install", event => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", event => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", event => {
  // Forward the original Request (method, headers, body and credentials
  // included) without caching or rewriting the response.
  event.respondWith(fetch(event.request));
});
