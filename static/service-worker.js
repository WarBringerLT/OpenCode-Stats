/* Pass-through service worker for OpenCode Stats.

   Registered only so Chromium treats this origin as installable and offers
   "Install app" on Android: the installability machinery still expects a
   real fetch handler, and an empty no-op handler is ignored. Every request
   is forwarded to the network untouched and nothing is ever cached, so HTML
   and API responses remain no-store and private statistics are never stored
   for offline use. Removing this file and its registration is safe: the
   dashboard only becomes non-installable in browsers that still gate the
   menu install on a service worker. */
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