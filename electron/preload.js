const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('xeroxflowDesktop', {
  isDesktop: true,
  platform: process.platform,
});
