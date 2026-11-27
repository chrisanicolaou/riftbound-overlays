// OBS WebSocket connection, used by both overlay.html and control.html.
// Copy this file to config.js (git-ignored) and put your password there. OBS shows it under
// Tools > WebSocket Server Settings > Show Connect Info. config.js, when present, overrides these values.
window.RB_CONFIG = {
  obsHost: '127.0.0.1',
  obsPort: 4455,
  obsPassword: '',
  cardHoldMs: 5000 // how long a played card stays up, in milliseconds
};
