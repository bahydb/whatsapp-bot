// The lists that are shown in more than one place: the pages, the features, and the first steps of a new owner.

const PAGES = [
  { key: 'overview', icon: 'home', onPhone: true },
  { key: 'commands', icon: 'chat', onPhone: true },
  { key: 'messages', icon: 'prompt', onPhone: true },
  { key: 'features', icon: 'sliders', onPhone: true },
  { key: 'schedule', icon: 'bell' }, // on a phone these four are behind "More"
  { key: 'media', icon: 'image' },
  { key: 'blacklist', icon: 'ban' },
  { key: 'settings', icon: 'gear' },
];

DashboardParts.menu = {
  get pages() {
    const counts = {
      commands: this.commands.length,
      schedule: this.scheduledMessages.length,
      media: this.mediaCount,
      blacklist: this.blacklist.length,
    };
    return PAGES.map((page) => ({ ...page, count: counts[page.key] }));
  },

  // The list on the Overview page and the tabs of the Features page.
  get features() {
    const { settings } = this;
    const onOff = (isOn) => (isOn ? { look: 'solid', state: this.t('on') } : { look: '', state: this.t('off') });
    const withKey = (isOn) => (isOn && !settings.has_gemini_api_key ? { look: 'warn', state: this.t('keyMissing') } : onOff(isOn));
    return [
      { key: 'stickers', icon: 'sticker', ...onOff(true) },
      { key: 'downloads', icon: 'download', ...onOff(true) },
      { key: 'voice', icon: 'mic', ...withKey(settings.transcription_enabled) },
      { key: 'summaries', icon: 'lines', ...withKey(settings.summary_enabled) },
      { key: 'groups', icon: 'users', ...onOff(true) },
    ];
  },

  openFeature(key) {
    this.featureTab = key;
    this.switchTab('features');
  },

  // Opens the page with the texts of the bot: all built-in commands, or only the texts about one subject.
  openTexts(subject) {
    this.messagesSubTab = subject ? 'system' : 'commands';
    this.systemCategoryFilter = 'all';
    this.searchTexts.messages = this.searchQueries.messages = subject;
    this.switchTab('messages');
  },

  // What somebody who has just installed the bot should do.
  get firstSteps() {
    const { settings } = this;
    return [
      { key: 'phone', icon: 'phone', done: this.wahaStatus.status === 'WORKING', open: () => this.openQrModal() },
      { key: 'owner', icon: 'key', done: !!settings.admin_phone_number, open: () => this.switchTab('settings') },
      { key: 'gemini', icon: 'mic', done: !!settings.has_gemini_api_key, open: () => this.openFeature('voice') },
      { key: 'command', icon: 'chat', done: this.commands.length > 0, open: () => this.openCreateCommandModal() },
    ];
  },

  // The phone does not count: a bot that lost its connection for a minute is not a new one.
  get showFirstSteps() {
    return !this.firstStepsHidden && this.firstSteps.some((step) => step.key !== 'phone' && !step.done);
  },

  hideFirstSteps() {
    this.firstStepsHidden = true;
    localStorage.setItem('waha_first_steps', 'hidden');
  },
};
