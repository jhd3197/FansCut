// Show the startup message while Vite loads the app and its styles in parallel.
import('./main.jsx').catch((error) => {
  console.error('FansCut failed to load', error);
  const status = document.getElementById('startup');
  if (!status) return;
  status.textContent = 'FansCut couldn’t open';
  document.querySelector('#root details').open = true;
});

// Register before the load event, even when the app is still downloading.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}
