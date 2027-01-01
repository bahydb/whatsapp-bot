// After an update of the bot, a page that is still open runs the old program. This loads the new one by itself,
// but only when nobody is in the middle of something.

const QUIET_SECONDS = 5; // so long nobody has touched the page
// What stays the way it was: the open tabs, filters and searches.
const KEPT_AFTER_UPDATE = [
  'featureTab', 'messagesSubTab', 'systemCategoryFilter', 'commandTypeFilter', 'searchTexts', 'searchQueries',
  'commandsLimit', 'mediaLimit', 'blacklistLimit',
];

DashboardParts.update = {
  // Called when the page starts: shows what was open before the update.
  continueAfterUpdate() {
    this._lastTouch = 0;
    for (const touch of ['pointerdown', 'keydown', 'wheel', 'touchmove']) {
      window.addEventListener(touch, () => { this._lastTouch = Date.now(); }, { passive: true, capture: true });
    }
    const before = this.readJson(sessionStorage.getItem('waha_before_update'));
    sessionStorage.removeItem('waha_before_update');
    if (!before) return;
    for (const name of KEPT_AFTER_UPDATE) this[name] = before[name] ?? this[name];
    this._scrollAfterUpdate = before.scroll;
  },

  // Called when the first data is there.
  async finishUpdate() {
    if (this._scrollAfterUpdate === undefined) return;
    const place = this._scrollAfterUpdate;
    delete this._scrollAfterUpdate;
    await this.$nextTick();
    this.addToast(this.t('dashboardUpdated'));
    // On a slow phone the page is still growing now, so the place may not exist yet.
    const end = Date.now() + 3000;
    const goBack = () => {
      const isTouched = this._lastTouch > 0; // somebody is scrolling already
      if (!isTouched) window.scrollTo(0, place);
      if (!isTouched && Math.abs(window.scrollY - place) > 1 && Date.now() < end) requestAnimationFrame(goBack);
      else history.scrollRestoration = 'auto';
    };
    goBack();
  },

  // Is something open, typed, running or just being used? Then the update waits.
  get isInUse() {
    const typed = [
      ...Object.values(this.credForm), ...Object.values(this.newTriggerInputs),
      this.newGeminiApiKey, this.newInstagramLogin, this.manualBanPhone, this.manualBanReason,
    ];
    return !!document.querySelector('dialog[open]') || this.hasChanges || this.hasUnsavedMessages
      || this.ytLiveLoginActive || Object.keys(this.busy).length > 0 || this.toasts.length > 0
      || typed.some((text) => (text || '').trim()) || Date.now() - this._lastTouch < QUIET_SECONDS * 1000;
  },

  // `newest` is the version of the page that the server has. It comes with every answer about the connection.
  loadUpdate(newest) {
    const isOld = newest && newest !== document.documentElement.dataset.version;
    // Only once for each version: if the new page does not arrive, the old one must not load again and again.
    if (!isOld || sessionStorage.getItem('waha_update') === newest || this.isInUse) return;
    const kept = Object.fromEntries(KEPT_AFTER_UPDATE.map((name) => [name, this[name]]));
    sessionStorage.setItem('waha_update', newest);
    sessionStorage.setItem('waha_before_update', JSON.stringify({ ...kept, scroll: window.scrollY }));
    history.scrollRestoration = 'manual'; // finishUpdate does this; the browser would do it too early
    window.location.reload();
  },
};
