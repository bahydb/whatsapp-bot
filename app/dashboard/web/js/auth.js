// Starting the page, logging in and out, and loading each page when it is opened.

// What each page reads from the server. The first one must work, the others may fail without an error on the page.
const PAGE_NEEDS = {
  overview: ['fetchSettings', 'fetchStorage', 'fetchCommands', 'fetchScheduledMessages', 'fetchBlacklist', 'pollWahaStatus'],
  commands: ['fetchCommands'],
  schedule: ['fetchScheduledMessages', 'startReadingGroups', 'fetchMedia'],
  messages: ['fetchBotMessages'],
  features: ['fetchSettings'],
  media: ['fetchMedia', 'fetchStorage'],
  blacklist: ['fetchBlacklist'],
  settings: ['fetchSettings', 'fetchMedia'],
};

DashboardParts.auth = {
  resetTabStates() {
    const pages = Object.keys(PAGE_NEEDS);
    this.tabState = Object.fromEntries(pages.map((page) => [page, { loading: false, loaded: false, error: '' }]));
  },

  async initApp() {
    this.resetTabStates();
    this.startMovement();
    this.continueAfterUpdate();
    this.currentTab = this._pageInAddress();
    window.addEventListener('popstate', () => this._openPage(this._pageInAddress())); // the "back" button
    window.addEventListener('beforeunload', (event) => {
      if (this.authenticated && (this.hasChanges || this.hasUnsavedMessages)) event.preventDefault(); // "Leave the page? Changes are not saved."
    });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) this.pollWahaStatus(); // while nobody looks at the page it does not ask
    });

    try {
      const data = await this.api('/api/settings/auth-check', { ignore401: true });
      if (data?.authenticated) this._enter(data.username);
    } catch (e) {
      this.loginError = e.message;
    } finally {
      this.checkingLogin = false;
    }
  },

  async submitLogin() {
    await this.work('login', '', async () => {
      this.loginError = '';
      try {
        const data = await this.api('/api/settings/login', { method: 'POST', body: this.loginForm, ignore401: true });
        this.loginForm = { username: '', password: '' };
        this.resetTabStates();
        this.smoothly(() => { this._enter(data.username); });
      } catch (e) {
        this.loginError = e.status === 401 ? this.t('errInvalidLogin') : e.message;
      }
    });
  },

  async _enter(username) {
    this.authenticated = true;
    this.currentUsername = username || '';
    const pages = new Set(['overview', this.currentTab]); // the menu shows the numbers and the switch of the overview
    await Promise.all([...pages].map((page) => this.ensureTabLoaded(page)));
    await this.finishUpdate();
  },

  async logout() {
    await this.api('/api/settings/logout', { method: 'POST', ignore401: true }).catch(() => {});
    this.undoChanges();
    this.smoothly(() => this._leave());
  },

  // Back to the login page, with every window closed.
  _leave() {
    this.authenticated = false;
    this.showCommandModal = this.showScheduleModal = this.showQrModal = this.showMobileMoreSheet = false;
    this.resolveConfirm(false);
    this.resetTabStates();
  },

  // -- pages: the address of a page ends with its name, like "#commands" ------------------------

  _pageInAddress() {
    const name = window.location.hash.slice(1);
    return name in PAGE_NEEDS ? name : 'overview';
  },

  switchTab(page) {
    if (page !== this._pageInAddress()) window.history.pushState(null, '', `#${page}`);
    this._openPage(page);
  },

  // Is this page on the screen? Not before its first data is there.
  isOpen(page) {
    return page === this.currentTab && !!this.tabState[page]?.loaded;
  },

  _openPage(page) {
    if (page !== this.currentTab) {
      this.turnPage(() => {
        this.currentTab = page;
        window.scrollTo(0, 0);
      });
    }
    this.showMobileMoreSheet = false;
    this.ensureTabLoaded(page);
  },

  // "Refresh" and "Try again": like the first time, so that an error is shown.
  async retryTab(page) {
    this.tabState[page].loaded = false;
    await this.ensureTabLoaded(page);
  },

  // The first time, a page shows "loading" and then maybe an error. Later it is refreshed without anybody noticing.
  async ensureTabLoaded(page) {
    const state = this.tabState[page];
    if (!this.authenticated || state.loading) return;
    const isFirstTime = !state.loaded;
    state.loading = isFirstTime;
    state.error = '';
    try {
      const [main, ...others] = PAGE_NEEDS[page];
      await Promise.all([this[main](isFirstTime), ...others.map((name) => this[name]())]);
      state.loaded = true;
    } catch (e) {
      if (!e.isAuth) state.error = e.message;
    } finally {
      state.loading = false;
    }
  },
};
