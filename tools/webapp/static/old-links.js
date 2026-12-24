/* The admin page was a page of its own at /admin until P8.48. This one sends its old links to the admin area of the
   app: /admin#ai -> /#/admin/ai, /admin#/sources?path=a -> /#/admin/sources?path=a, /admin#hist -> /#/admin/logs/hist. */
const [path, qs] = location.hash.replace(/^#\/?/, '').split('?');
const OLD = /** @type {Record<string, string>} */ ({ usage: 'logs/usage', hist: 'logs/hist', queue: 'sources', progress: 'sources' });
const to = path === 'pipeline' ? 'sources?pipeline=1' : (OLD[path] || path) + (qs ? '?' + qs : '');
location.replace('/#/admin' + (to ? '/' + to : ''));
export {};
