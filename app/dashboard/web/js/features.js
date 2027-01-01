// The Features page: YouTube and Instagram logins, the Gemini key, and the list of the latest voice messages.
// The switches and fields of that page are saved by the bar "You have unsaved changes", see settings.js.

const YOUTUBE_WORKS = ['authenticated', 'recovered'];
const VOICE_LIMITS = [5, 10, 20, 30, 40, 60].map((minutes) => minutes * 60);

DashboardParts.features = {
  // -- YouTube login --------------------------------------------------------------------------

  get ytStatus() {
    const status = this.settings.youtube_cookie_status || 'missing';
    return { isGood: YOUTUBE_WORKS.includes(status), text: this.t(`yt_${status}`) };
  },

  // Asks the server to do something with the login, and shows afterwards how it is.
  async _askYouTube(address, doneText, failText) {
    await this.work('youtube', failText, async () => {
      const data = (await this.api(`/api/settings/${address}`, { method: 'POST' })) || {};
      await this.fetchSettings();
      const failed = data.success === false || data.authenticated === false; // the second one: nobody is logged in
      if (failed) throw new Error(data.message || data.detail || '');
      if (doneText) this.addToast(doneText);
    });
  },

  async startYouTubeLiveLogin() {
    await this.work('youtube', this.t('errYtBrowser'), async () => {
      const data = (await this.api('/api/settings/youtube-browser/start', { method: 'POST' })) || {};
      if (!data.active) throw new Error(data.detail || '');
      this.ytLiveLoginActive = true;
      this.ytNovncUrl = data.novnc_url || '';
    });
  },

  async finishYouTubeLiveLogin() {
    await this._askYouTube('youtube-browser/finish', this.t('ytLoginSaved'), this.t('errYtLogin'));
  },

  async stopYouTubeLiveLogin() {
    await this._askYouTube('youtube-browser/stop', '', this.t('errYtBrowser'));
  },

  async refreshYouTubeCookiesNow() {
    await this._askYouTube('refresh-youtube-cookies', this.t('ytRefreshed'), this.t('errYtLogin'));
  },

  async updateYtdlpNow() {
    await this.work('ytdlp', this.t('errYtUpdate'), async () => {
      const data = (await this.api('/api/settings/update-ytdlp', { method: 'POST' })) || {};
      await this.fetchSettings();
      if (!data.updated) throw new Error(data.message || data.detail || '');
      this.addToast(data.message || this.t('saved'));
    });
  },

  // -- Instagram login ------------------------------------------------------------------------

  get igStatus() {
    const status = this.settings.instagram_status || 'guest';
    const [look = '', icon] = { logged_in: ['solid', 'check'], ended: ['warn', 'alert'] }[status] || [];
    return { isLoggedIn: status === 'logged_in', look, icon, text: this.t(`ig_${status}`) };
  },

  // The server answers with one word: "logged_in", or what went wrong. Returns whether the bot is logged in now.
  async _askInstagram(action, body) {
    let isLoggedIn = false;
    await this.work('instagram', this.t('errRequestFailed'), async () => {
      const { status } = await this.api(`/api/settings/instagram/${action}`, { method: 'POST', body });
      await this.fetchSettings();
      isLoggedIn = status === 'logged_in';
      const reason = action === 'log-in' && status === 'ended' ? 'refused' : status;
      if (!isLoggedIn) throw new Error(this.t(`igError_${reason}`));
      this.addToast(this.t('igWorks'));
    });
    return isLoggedIn;
  },

  async logInToInstagram() {
    if (!(await this._askInstagram('log-in', { login: this.newInstagramLogin }))) return;
    this.newInstagramLogin = '';
    this.showInstagramLogin = false;
  },

  async checkInstagramLogin() {
    await this._askInstagram('check');
  },

  async removeInstagramLogin() {
    if (!(await this.confirmDanger(this.t('igRemove'), this.t('confirmRemoveIg')))) return;
    await this.work('instagram', this.t('errDelete'), async () => {
      await this.api('/api/settings/instagram/log-out', { method: 'POST' });
      await this.fetchSettings();
      this.addToast(this.t('deleted'));
    });
  },

  // -- voice messages -------------------------------------------------------------------------

  // The choices for the longest voice message, in seconds. Another number that was saved before stays a choice.
  get voiceLimits() {
    const saved = Number(this.savedSettings.transcribe_max_audio_seconds) || VOICE_LIMITS[1];
    return [...new Set([...VOICE_LIMITS, saved])].sort((a, b) => a - b);
  },

  minutesText(minutes) {
    const number = Math.round(minutes * 100) / 100;
    return this.lang === 'ar' ? fillCountdown('{minutes} دقيقة', { minutes: number }) : this.t('minutes', { count: number });
  },

  async testGeminiConnection() {
    await this.work('geminiTest', '', async () => {
      const body = {};
      if (this.newGeminiApiKey) body.api_key = this.newGeminiApiKey;
      if (this.settings.gemini_merge_model) body.model_id = this.settings.gemini_merge_model;
      this.geminiTestResult = null;
      try {
        this.geminiTestResult = await this.api('/api/settings/test-gemini', { method: 'POST', body });
      } catch (e) {
        if (!e.isAuth) this.geminiTestResult = { success: false, message: e.message };
      }
    });
  },

  async removeGeminiKey() {
    if (!(await this.confirmDanger(this.t('removeKey'), this.t('confirmRemoveKey')))) return;
    await this.work('geminiKey', this.t('errSave'), async () => {
      const data = await this.api('/api/settings', { method: 'POST', body: { gemini_api_key: '' } });
      this.newGeminiApiKey = '';
      this.useSettings(data);
      if (data.has_gemini_api_key) throw new Error(this.t('errKeyInEnv'));
      this.addToast(this.t('deleted'));
    });
  },

  async resetDialectVocab() {
    if (!(await this.confirmDanger(this.t('dialectWordsReset'), this.t('confirmResetWords')))) return;
    await this.work('dialectWords', this.t('errSave'), async () => {
      const data = await this.api('/api/settings/transcription/reset-vocab', { method: 'POST' });
      this.useSettings({ transcribe_dialect_vocab: data.transcribe_dialect_vocab }, data);
      this.addToast(this.t('saved'));
    });
  },

  async fetchTranscriptionHistory() {
    await this.work('history', this.t('errRequestFailed'), async () => {
      const data = await this.api('/api/settings/transcription/history');
      this.transcriptionHistory = (data && data.history) || [];
    });
  },

  // What the third model did, from names like "judged_triple_with_audio" and "skipped_high_agreement".
  judgeText(action) {
    if (action === 'skipped_high_agreement') return this.t('judgeNotNeeded');
    if (!action.startsWith('judged')) return this.t('judgeNotAsked');
    return action.endsWith('with_audio') ? this.t('judgeListened') : this.t('judgeRead');
  },
};
