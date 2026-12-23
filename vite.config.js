// Optional: lets `npx vite` serve the static front end. The app itself is zero-build
// (python3 server.py); the /api routes only exist on the Python server or the hosted preview.
export default { root: 'web', build: { outDir: '../dist', emptyOutDir: true } };
