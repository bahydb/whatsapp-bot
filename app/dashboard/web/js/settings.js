// Reading and saving the settings, and the Settings page.

DashboardParts.settings = {
  async fetchSettings(mustWork = false) {
    await this.load('/api/settings', (data) => this.useSettings(data || {}), mustWork);
  },

  // Shows the values of the server, but keeps what was typed and not saved yet (except in the fields of `justSaved`).
  useSettings(data, justSaved = {}) {
    for (const [name, value] of Object.entries(data)) {
      if (name in justSaved || !this._isChanged(name)) this.settings[name] = value;
    }
    this.savedSettings = { ...this.savedSettings, ...data };
    if (data.youtube_browser) {
      this.ytLiveLoginActive = !!data.youtube_browser.live_login_active;
      this.ytNovncUrl = data.youtube_browser.novnc_url || '';
    }
  },

  // -- the bar "You have unsaved changes" -----------------------------------------------------

  _isChanged(name) {
    return name in this.savedSettings && String(this.settings[name]) !== String(this.savedSettings[name]);
  },

  // Everything that was changed and is not saved yet, like { summary_enabled: false }.
  get changes() {
    const names = Object.keys(this.savedSettings).filter((name) => this._isChanged(name));
    const changes = Object.fromEntries(names.map((name) => [name, this.settings[name]]));
    const key = this.newGeminiApiKey.trim();
    return key ? { ...changes, gemini_api_key: key } : changes;
  },

  get hasChanges() {
    return Object.keys(this.changes).length > 0;
  },

  undoChanges() {
    for (const name of Object.keys(this.changes)) {
      if (name in this.settings) this.settings[name] = this.savedSettings[name];
    }
    this.newGeminiApiKey = '';
  },

  async saveChanges() {
    if (this._showWrongField()) return;
    await this.work('settings', this.t('errSave'), async () => {
      const { changes } = this;
      this.useSettings(await this.api('/api/settings', { method: 'POST', body: changes }), changes);
      this.newGeminiApiKey = '';
      this.addToast(this.t('saved'));
    });
  },

  // A number that is missing, too big or too small: opens the place where it is, and the browser says what is wrong.
  _showWrongField() {
    const field = [...document.querySelectorAll('[data-feature] input')].find((input) => !input.checkValidity());
    if (!field) return false;
    this.openFeature(field.closest('[data-feature]').dataset.feature);
    if (field.closest('details')) field.closest('details').open = true;
    setTimeout(() => field.reportValidity(), 300); // it can only be reached when the fold has opened
    return true;
  },

  // -- fields that show a value in another unit than it is saved in -----------------------------

  get summaryMinutes() {
    const seconds = this.settings.summary_max_media_seconds;
    return seconds === '' ? '' : Math.round((seconds / 60) * 100) / 100;
  },

  set summaryMinutes(minutes) {
    this.settings.summary_max_media_seconds = minutes === '' ? '' : Math.round(minutes * 60);
  },

  get stickerKilobytes() {
    const bytes = this.settings.sticker_max_bytes;
    return bytes === '' ? '' : Math.round(bytes / 1024);
  },

  set stickerKilobytes(size) {
    this.settings.sticker_max_bytes = size === '' ? '' : Math.round(size * 1024);
  },

  // -- the Settings page ------------------------------------------------------------------------

  get addresses() {
    return [
      { name: this.t('addressPage'), url: window.location.origin },
      { name: this.t('addressWebhook'), url: this.settings.webhook_url },
      { name: this.t('addressWaha'), url: this.settings.waha_dashboard_url },
    ].filter((address) => address.url);
  },

  async testTicketAlert() {
    await this.work('ticketTest', this.t('errRequestFailed'), async () => {
      const data = await this.api('/api/settings/test-ticket-alert', { method: 'POST' });
      this.addToast(this.t('testSent', { count: ((data && data.sent) || []).length }));
    });
  },

  async changeCredentials() {
    await this.work('login', this.t('errSave'), async () => {
      const data = await this.api('/api/settings/change-credentials', { method: 'POST', body: this.credForm });
      this.addToast(this.t('saved'));
      this.currentUsername = data.username || this.currentUsername;
      this.credForm = { old_password: '', new_username: '', new_password: '' };
      this.showNewPassword = this.showOldPassword = false;
    });
  },

  // -- the sticker that protects the owner --------------------------------------------------

  async uploadOwnerProtectSticker(event) {
    const file = event.target.files[0];
    if (!file) return;
    await this.work('ownerSticker', this.t('errUpload'), async () => {
      const body = new FormData();
      body.append('file', file);
      const data = await this.api('/api/settings/owner-protect-sticker', { method: 'POST', body });
      this.useSettings(data, data);
      this.addToast(this.t('saved'));
    });
    event.target.value = '';
  },

  async selectOwnerProtectStickerFromMedia() {
    if (!this.ownerProtectStickerMediaId) return;
    await this.work('ownerSticker', this.t('errSave'), async () => {
      const body = { media_id: parseInt(this.ownerProtectStickerMediaId, 10) };
      this.ownerProtectStickerMediaId = ''; // so that the same picture can be chosen again
      const data = await this.api('/api/settings/owner-protect-sticker-from-media', { method: 'POST', body });
      this.useSettings(data, data);
      this.addToast(this.t('saved'));
    });
  },

  async clearOwnerProtectSticker() {
    await this.work('ownerSticker', this.t('errDelete'), async () => {
      await this.api('/api/settings/owner-protect-sticker', { method: 'DELETE' });
      const none = { has_owner_protect_sticker: false, owner_protect_sticker_preview: '' };
      this.useSettings(none, none);
      this.addToast(this.t('deleted'));
    });
  },
};
