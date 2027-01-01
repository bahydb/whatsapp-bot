// The page "Built-in commands": those commands, every text of the bot, and what stays silent.

DashboardParts.messages = {
  // Reads all texts again, but keeps what was typed and not saved yet (except in the text called `forget`).
  async fetchBotMessages(mustWork = false, forget = '') {
    await this.load('/api/bot-messages', (data) => {
      const typed = {};
      for (const msg of [...this.botMessages.errors, ...this.botMessages.system]) {
        if (msg.text !== msg.saved_text && msg.key !== forget) typed[msg.key] = msg.text;
      }
      const withTyped = (list) => list.map((msg) => ({ ...msg, saved_text: msg.text, text: typed[msg.key] ?? msg.text }));
      this.botMessages = { ...data, errors: withTyped(data.errors), system: withTyped(data.system) };
    }, mustWork);
  },

  // Only the commands or texts that contain what was typed into the search field.
  _searchIn(list) {
    return list.filter((item) => this.isFound('messages', [
      item.key, item.name, item.name_en, item.description, item.description_en, item.text, ...(item.triggers || []),
    ]));
  },

  get filteredBuiltinCommands() {
    return this._searchIn(this.botMessages.commands);
  },

  // The texts of the open tab: the errors, or everything else.
  get visibleMessages() {
    if (this.messagesSubTab === 'errors') return this._searchIn(this.botMessages.errors);
    const aboutGroups = /^sys_(kick|ban|unban|righthand|group_alert|mention_list|saveit)/;
    const filter = this.systemCategoryFilter;
    return this._searchIn(this.botMessages.system).filter(
      (msg) => filter === 'all' || aboutGroups.test(msg.key) === (filter === 'moderation')
    );
  },

  // Are any error or system texts typed and not saved yet?
  get hasUnsavedMessages() {
    return [...this.botMessages.errors, ...this.botMessages.system].some((msg) => msg.text !== msg.saved_text);
  },

  // Are all texts of the open tab muted together?
  get isTabMuted() {
    return !!this.botMessages.section_silence[this.messagesSubTab === 'errors' ? 'error' : 'system'];
  },

  isMuted(msg) {
    return this.isTabMuted || !!msg.is_silent;
  },

  // Saves a change of one command ("commands") or one text ("messages"). Returns what is saved now, or nothing when it failed.
  async _saveBotItem(kind, item, change, doneText, failText) {
    let saved;
    await this.work(item.key, failText, async () => {
      saved = (await this.api(`/api/bot-messages/${kind}/${item.key}`, { method: 'PUT', body: change })).item;
      this.addToast(doneText);
    });
    return saved;
  },

  async toggleBuiltinCommand(cmd) {
    const enabled = !cmd.enabled;
    const name = this.getCommandName(cmd);
    const done = enabled ? this.t('nameIsOn', { name }) : this.t('nameIsOff', { name });
    const saved = await this._saveBotItem('commands', cmd, { enabled }, done, this.t('errSave'));
    if (saved) cmd.enabled = saved.enabled;
  },

  async addBuiltinTrigger(cmd) {
    const words = (this.newTriggerInputs[cmd.key] || '')
      .split(/[,،\n]+/)
      .map((word) => word.trim())
      .filter(Boolean)
      .map((word) => (word.startsWith('-') ? word : `-${word}`));
    if (!words.length) return;
    for (const word of words) {
      const other = this.botMessages.commands.find((c) => c.key !== cmd.key && c.triggers.includes(word));
      if (other) return void this.addToast(this.t('errWordTaken', { word, name: this.getCommandName(other) }), 'error');
    }
    const triggers = [...new Set([...cmd.triggers, ...words])];
    const saved = await this._saveBotItem('commands', cmd, { triggers }, this.t('saved'), this.t('errSave'));
    if (!saved) return;
    cmd.triggers = saved.triggers;
    this.newTriggerInputs[cmd.key] = '';
  },

  async removeBuiltinTrigger(cmd, idx) {
    if (cmd.triggers.length <= 1) return;
    const triggers = cmd.triggers.filter((_, i) => i !== idx);
    const saved = await this._saveBotItem('commands', cmd, { triggers }, this.t('deleted'), this.t('errDelete'));
    if (saved) cmd.triggers = saved.triggers;
  },

  async toggleSectionSilence(section) {
    const silent = !this.botMessages.section_silence[section];
    await this.work(`mute_${section}`, this.t('errSave'), async () => {
      await this.api(`/api/bot-messages/silence-section/${section}`, { method: 'PUT', body: { silent } });
      this.botMessages.section_silence[section] = silent;
      this.addToast(silent ? this.t('allMuted') : this.t('allUnmuted'));
    });
  },

  async toggleMessageSilence(msg) {
    const name = this.getCommandName(msg);
    const change = { is_silent: !msg.is_silent };
    const done = change.is_silent ? this.t('nameIsMuted', { name }) : this.t('nameIsOn', { name });
    const saved = await this._saveBotItem('messages', msg, change, done, this.t('errSave'));
    if (saved) msg.is_silent = saved.is_silent;
  },

  async saveBotMessageText(msg) {
    const change = { text: msg.text, is_silent: msg.is_silent };
    const saved = await this._saveBotItem('messages', msg, change, this.t('saved'), this.t('errSave'));
    if (!saved) return;
    msg.saved_text = saved.text;
    this.fetchSettings(); // some texts are also shown on the Features page
  },

  async resetBotItem(key) {
    if (!(await this.confirmDanger(this.t('resetItem'), this.t('confirmReset')))) return;
    await this.work(key, this.t('errSave'), async () => {
      await this.api(`/api/bot-messages/reset/${key}`, { method: 'POST' });
      await Promise.all([this.fetchBotMessages(false, key), this.fetchSettings()]);
      this.addToast(this.t('saved'));
    });
  },

  insertPlaceholder(msg, placeholder) {
    const text = msg.text || '';
    msg.text = !text || /[ \n]$/.test(text) ? text + placeholder : `${text} ${placeholder}`;
  },
};
