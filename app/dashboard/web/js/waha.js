// The WhatsApp connection: its status, the switches of the bot, and the window with the QR code.

// What each status means: is it good, does it need time, or is something wrong? And the icon for it.
// Its words are in i18n.js under "wa_<status>" and "waAbout_<status>".
const CONNECTIONS = {
  UNKNOWN: ['wait', 'clock'],
  STARTING: ['wait', 'clock'],
  SCAN_QR_CODE: ['wait', 'qr'],
  WORKING: ['good', 'check'],
  OFF: ['bad', 'power'], // WhatsApp works, but the bot is switched off
  STOPPED: ['bad', 'stop'],
  FAILED: ['bad', 'alert'],
  NO_ANSWER: ['bad', 'unplugged'], // the program WAHA does not run
};
const QR_SECONDS = 20; // then WhatsApp wants a new code

DashboardParts.waha = {
  get connection() {
    const { online, status } = this.wahaStatus;
    let key = status in CONNECTIONS ? status : 'UNKNOWN';
    if (status && !online) key = 'NO_ANSWER';
    if (key === 'WORKING' && !this.settings.bot_enabled) key = 'OFF';
    const [tone, icon] = CONNECTIONS[key];
    return { key, tone, icon, title: this.t(`wa_${key}`), text: this.t(`waAbout_${key}`) };
  },

  get isWahaRunning() {
    return !!this.wahaStatus.online && !['', 'STOPPED'].includes(this.wahaStatus.status);
  },

  // Asks for the status now, and again after 10 seconds. After 3 seconds while something is changing.
  async pollWahaStatus() {
    if (!this.authenticated || this._isPolling) return;
    this._isPolling = true;
    clearTimeout(this._pollTimer);
    try {
      this.wahaStatus = (await this.api('/api/waha/status')) || this.wahaStatus;
      this.connectionLost = false;
      if (this.showQrModal && this.wahaStatus.status === 'WORKING') {
        this.closeQrModal();
        this.addToast(this.t('phoneLinked'));
      }
      this.loadUpdate(this.wahaStatus.page_version);
    } catch (e) {
      if (e.isNetwork) this.connectionLost = true;
    } finally {
      this._isPolling = false;
      const pause = this.wahaStatus.status === 'WORKING' ? 10000 : 3000;
      if (this.authenticated && !document.hidden) this._pollTimer = setTimeout(() => this.pollWahaStatus(), pause);
    }
  },

  // -- the two switches, saved at once ----------------------------------------------------------

  // Not before the page knows whether the bot is on.
  get canSwitchBot() {
    return !!this.tabState.overview?.loaded && !this.isBusy('bot');
  },

  async toggleBotMaster() {
    await this.work('bot', this.t('errSave'), async () => {
      const data = await this.api('/api/settings/toggle-bot', { method: 'POST' });
      this.useSettings(data, data);
      this.addToast(data.bot_enabled ? this.t('botIsOn') : this.t('botIsOff'));
    });
  },

  async toggleGroups() {
    await this.work('groups', this.t('errSave'), async () => {
      const data = await this.api('/api/settings/toggle-groups', { method: 'POST' });
      this.useSettings(data, data);
      this.addToast(data.reply_in_groups ? this.t('groupsOnAbout') : this.t('groupsOffAbout'));
    });
  },

  // -- start, stop, restart ---------------------------------------------------------------------

  async _askWaha(address, doneText) {
    await this.work('whatsapp', this.t('errRequestFailed'), async () => {
      await this.api(`/api/waha/${address}`, { method: 'POST' });
      this.addToast(doneText);
      await this.pollWahaStatus();
    });
  },

  async startWahaSession() {
    await this._askWaha('session/start', this.t('waStarting'));
  },

  async stopWahaSession() {
    if (this.isBusy('whatsapp') || !(await this.confirmDanger(this.t('stop'), this.t('confirmStop')))) return;
    await this._askWaha('session/stop', this.t('waStopped'));
  },

  async restartWahaEngine() {
    if (this.isBusy('whatsapp') || !(await this.confirmDanger(this.t('restart'), this.t('confirmRestart')))) return;
    await this._askWaha('session/restart', this.t('waRestarting'));
  },

  async syncWebhook() {
    await this._askWaha('sync-webhook', this.t('syncDone'));
  },

  // -- the QR code ------------------------------------------------------------------------------

  async openQrModal() {
    this.showQrModal = true;
    clearInterval(this._qrTimer);
    this._qrTimer = setInterval(() => {
      this.qrCountdown -= 1;
      if (this.qrCountdown < 1) this.fetchQrCode();
    }, 1000);
    await this.fetchQrCode();
  },

  closeQrModal() {
    this.showQrModal = false;
    clearInterval(this._qrTimer);
  },

  async fetchQrCode() {
    this.qrCountdown = QR_SECONDS;
    await this.work('qr', '', async () => {
      const data = await this.api('/api/waha/qr-data').catch((e) => ({ error: e.message }));
      this.qrDataUrl = data.data_url || '';
      this.qrError = data.error || this.t('qrNotReady');
    });
  },
};
