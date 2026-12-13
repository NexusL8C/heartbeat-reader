// Default endpoints for VitalGuard Web Viewer.
// When deployed to AWS, replace with HttpApiUrl & WebSocketUrl from `sam deploy`.
window.VITALGUARD_CONFIG = {
  apiUrl: window.location.origin.startsWith('http') ? window.location.origin : 'http://localhost:8000',
  wsUrl:
    window.location.origin.startsWith('https')
      ? window.location.origin.replace('https://', 'wss://') + '/ws'
      : window.location.origin.startsWith('http')
      ? window.location.origin.replace('http://', 'ws://') + '/ws'
      : 'ws://localhost:8000/ws',
  userId: 'demo-user',
};
