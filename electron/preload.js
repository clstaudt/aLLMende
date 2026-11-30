'use strict';

// The only bridge between the page and the app: a small, explicit API.
const { contextBridge, ipcRenderer } = require('electron');

function subscribe(channel, callback) {
  const handler = (_event, data) => callback(data);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
}

contextBridge.exposeInMainWorld('allmende', {
  platform: process.platform,
  getState: () => ipcRenderer.invoke('allmende:get-state'),
  setSharing: (enabled) => ipcRenderer.invoke('allmende:set-sharing', enabled),
  updateSettings: (patch) => ipcRenderer.invoke('allmende:update-settings', patch),
  createInvite: () => ipcRenderer.invoke('allmende:create-invite'),
  copy: (text) => ipcRenderer.invoke('allmende:copy', text),
  setLoginItem: (on) => ipcRenderer.invoke('allmende:set-login-item', on),
  restartCore: () => ipcRenderer.invoke('allmende:restart-core'),
  hide: () => ipcRenderer.invoke('allmende:hide'),
  quit: () => ipcRenderer.invoke('allmende:quit'),
  onState: (callback) => subscribe('allmende:state', callback),
  onShowView: (callback) => subscribe('allmende:show-view', callback),
});
